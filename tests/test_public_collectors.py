"""Offline unit tests for live public collectors and hardened existing collectors."""

import json
import os
import struct
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "collectors"))

import arxiv_quantum as aq  # noqa: E402
import btc_pq_status as bps  # noqa: E402
import cirg_watch as cw  # noqa: E402
import ecdlp_pairings as ep  # noqa: E402
import github_pqc as gp  # noqa: E402
import tls_pqc as tp  # noqa: E402


def _make_server_hello(group_id, hrr=False):
    rand = tp.HELLO_RETRY_RANDOM if hrr else b"\x11" * 32
    ks_payload = struct.pack("!H", group_id) if hrr else struct.pack("!HH", group_id, 4) + b"\x00\x01\x02\x03"
    ks_ext = struct.pack("!HH", 0x0033, len(ks_payload)) + ks_payload
    body = (
        struct.pack("!H", 0x0303)
        + rand
        + struct.pack("!B", 0)
        + struct.pack("!H", 0x1302)
        + struct.pack("!B", 0)
        + struct.pack("!H", len(ks_ext))
        + ks_ext
    )
    hs = struct.pack("!B", 0x02) + len(body).to_bytes(3, "big") + body
    return struct.pack("!BHH", 0x16, 0x0303, len(hs)) + hs


class PublicCollectorsTest(unittest.TestCase):
    def test_tls_client_hello_and_server_hello_parser(self):
        ch = tp.build_tls13_client_hello("cloudflare.com", [tp.GROUP_X25519MLKEM768, tp.GROUP_X25519])
        self.assertEqual(ch[0], 0x16)
        self.assertEqual(ch[5], 0x01)

        hrr_pkt = _make_server_hello(tp.GROUP_X25519MLKEM768, hrr=True)
        gid, is_hrr = tp.parse_server_hello_group(hrr_pkt)
        self.assertEqual(gid, tp.GROUP_X25519MLKEM768)
        self.assertTrue(is_hrr)

        sh_pkt = _make_server_hello(tp.GROUP_X25519, hrr=False)
        gid2, is_hrr2 = tp.parse_server_hello_group(sh_pkt)
        self.assertEqual(gid2, tp.GROUP_X25519)
        self.assertFalse(is_hrr2)

    def test_btc_bip_header_parser(self):
        sample = """<pre>
  BIP: 360
  Title: Pay-to-Merkle-Root (P2MR)
  Status: Draft
  Version: 0.12.1
  Assigned: 2024-12-18
</pre>"""
        parsed = bps.parse_bip_header(sample)
        self.assertEqual(parsed["title"], "Pay-to-Merkle-Root (P2MR)")
        self.assertEqual(parsed["status"], "Draft")
        self.assertEqual(parsed["version"], "0.12.1")

    def test_cirg_parsers_strip_styles_and_extract_dates(self):
        home = '<a href="statements/1/">Stmt 1</a><a href="/statements/2/">Stmt 2</a>'
        self.assertEqual(cw.parse_statement_links(home), [1, 2])

        page = (
            "<html><head><style>" + ("x" * 3500) + "</style></head>"
            "<body><h1>Initial Assessment &amp; Notes</h1><p>Published November 30, 2026.</p></body></html>"
        )
        parsed = cw.parse_statement_page(page, 1, "https://cirg.org/statements/1/")
        self.assertEqual(parsed["title"], "Initial Assessment & Notes")
        self.assertEqual(parsed["date"], "November 30, 2026")

    def test_exact_36_month_range_never_skips_february(self):
        # March 31 and January 31 used to skip February under timedelta(days=i*30.44)
        for day in (datetime(2026, 3, 31), datetime(2026, 1, 31), datetime(2026, 12, 31)):
            m_aq = aq.generate_month_range(years_back=3, today=day)
            m_gp = gp.generate_month_range(years_back=3, today=day)
            self.assertEqual(len(m_aq), 36)
            self.assertEqual(len(m_gp), 36)
            self.assertEqual(len(set(m_aq)), 36)
            self.assertEqual(m_aq, m_gp)

    def test_github_pqc_preserves_prior_file_on_api_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "processed")
            os.makedirs(out_dir)
            out_file = os.path.join(out_dir, "activity.json")
            prior = '{"metadata": {"mock": false}, "repos": [{"name": "ok", "stars": 99}]}'
            with open(out_file, "w") as f:
                f.write(prior)
            with (
                mock.patch.object(gp, "OUTPUT_DIR", out_dir),
                mock.patch.object(gp, "RAW_DIR", os.path.join(tmp, "raw")),
                mock.patch.object(gp, "fetch_live_data", side_effect=gp.FetchError("rate limited")),
                mock.patch.object(sys, "argv", ["github_pqc.py"]),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    gp.main()
            self.assertNotEqual(ctx.exception.code, 0)
            with open(out_file) as f:
                self.assertEqual(f.read(), prior)

    def test_new_public_collectors_preserve_prior_on_error(self):
        for mod, fn_name, argv in (
            (tp, "collect_live", ["tls_pqc.py"]),
            (bps, "collect_live", ["btc_pq_status.py"]),
            (cw, "collect_live", ["cirg_watch.py"]),
            (ep, "collect_live", ["ecdlp_pairings.py"]),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                out_file = os.path.join(tmp, "out.json")
                prior = '{"preserved": true}'
                with open(out_file, "w") as f:
                    f.write(prior)
                with (
                    mock.patch.object(mod, "OUTPUT_PATH", out_file),
                    mock.patch.object(mod, fn_name, side_effect=RuntimeError("network down")),
                    mock.patch.object(sys, "argv", argv),
                ):
                    with self.assertRaises(SystemExit) as ctx:
                        mod.main()
                self.assertNotEqual(ctx.exception.code, 0)
                with open(out_file) as f:
                    self.assertEqual(f.read(), prior)

    def test_tls_ambiguous_alert_stays_unknown_and_repeatable_rejection_is_false(self):
        # internal_error (80) must NOT mark X25519 fallback dropped
        with mock.patch.object(
            tp,
            "probe_group",
            side_effect=[
                ("X25519MLKEM768", tp.GROUP_X25519MLKEM768, True),
                tp.TLSAlertError("internal_error", alert_desc=80),
            ],
        ):
            res = tp.probe_target("example.com", "Example")
        self.assertIsNone(res["x25519_fallback_accepted"])
        self.assertEqual(res["fallback_alert_desc"], 80)

        # Repeatable handshake_failure (40) confirms fallback dropped
        with mock.patch.object(
            tp,
            "probe_group",
            side_effect=[
                ("X25519MLKEM768", tp.GROUP_X25519MLKEM768, True),
                tp.TLSAlertError("handshake_failure", alert_desc=40),
                tp.TLSAlertError("handshake_failure", alert_desc=40),
            ],
        ):
            res2 = tp.probe_target("example.com", "Example")
        self.assertFalse(res2["x25519_fallback_accepted"])

    def test_cirg_all_statement_fetches_failing_raises_instead_of_overwriting(self):
        home = "<h1>Cryptography Incident Review Group</h1><a href='statements/1/'>1</a>"
        with mock.patch.object(cw, "fetch_html", side_effect=[home, OSError("timeout")]):
            with self.assertRaises(RuntimeError):
                cw.collect_live(prior_statements=[{"number": 1, "title": "Known Title", "date": "November 30, 2026"}])

    def test_github_pqc_rejects_incomplete_search_results(self):
        with self.assertRaises(gp.FetchError):
            gp._validate_search_response({"total_count": 42, "incomplete_results": True}, "test")
        with self.assertRaises(gp.FetchError):
            gp._validate_search_response({"incomplete_results": False}, "missing count")
        self.assertEqual(gp._validate_search_response({"total_count": 42, "incomplete_results": False}, "ok"), 42)

    def _sample_llms_txt(self):
        return """# ecdlp.live

## Prime & Extension-Field Track (20 Curves)
- [ECDLP-64](https://ecdlp.live/curve/ecdlp-64): 64-bit curve (2^32 ops; Multi-core CPU).
- [ECDLP-80](https://ecdlp.live/curve/ecdlp-80): 80-bit curve (2^40 ops; Single-GPU).

## Pairing-Friendly Track (26 Curves: 17 Main Ladder + 9 Auxiliary)

- [SS-36](https://ecdlp.live/curve/ss-36): k=2 pairing curve (36b r, 76b GF(p^2), 2^18 ops; Supersingular k=2).
- [SS-52](https://ecdlp.live/curve/ss-52): k=2 pairing curve (52b r, 108b GF(p^2), 2^26 ops; Supersingular k=2).
- [SS-68](https://ecdlp.live/curve/ss-68): Auxiliary; k=2 pairing curve (60b r, 136b GF(p^2), 2^30 ops; Auxiliary curve).
- [SS-128](https://ecdlp.live/curve/ss-128): k=2 pairing curve (126b r, 256b GF(p^2), ~2^34 NFS; Supersingular k=2).
- [SS-192](https://ecdlp.live/curve/ss-192): k=2 pairing curve (190b r, 384b GF(p^2), ~2^42 NFS; Supersingular k=2).
- [SS-224](https://ecdlp.live/curve/ss-224): Auxiliary; k=2 pairing curve (222b r, 448b GF(p^2), ~2^46 NFS; Auxiliary).
- [BN-96](https://ecdlp.live/curve/bn-96): k=12 pairing curve (96b r, 1141b GF(p^12), ~2^47 ops; Barreto-Naehrig k=12).
- [MNT4-126](https://ecdlp.live/curve/mnt4-126): k=4 pairing curve (126b r, 503b GF(p^4), ~2^52 NFS; Ordinary k=4).
- [MNT6-124](https://ecdlp.live/curve/mnt6-124): k=6 pairing curve (124b r, 744b GF(p^6), ~2^54 exTNFS; Ordinary k=6).
- [CP3-240](https://ecdlp.live/curve/cp3-240): k=3 pairing curve (118b r, 720b GF(p^3), ~2^57 NFS; Cocks-Pinch k=3).
- [MNT6-159](https://ecdlp.live/curve/mnt6-159): k=6 pairing curve (158b r, 954b GF(p^6), ~2^58 exTNFS; Ordinary k=6).
- [BLS12-184](https://ecdlp.live/curve/bls12-184): k=12 pairing curve (124b r, 2208b GF(p^12), ~2^61 ops; Mini-BLS12 k=12).
- [BN-128](https://ecdlp.live/curve/bn-128): k=12 pairing curve (128b r, 1536b GF(p^12), 2^64 ops; Barreto-Naehrig k=12).
- [MNT4-298](https://ecdlp.live/curve/mnt4-298): k=4 pairing curve (298b r, 1192b GF(p^4), ~2^75 NFS; Retired libsnark).
- [BLS12-256](https://ecdlp.live/curve/bls12-256): k=12 pairing curve (172b r, 3070b GF(p^12), ~2^85 ops; Barreto-Lynn-Scott k=12).
- [RFC 6509](https://ecdlp.live/curve/rfc6509): Production pairing canary (1022b r, 2048b GF(p^2), ~2^97 NFS; IETF RFC 6509).
- [BN254](https://ecdlp.live/curve/bn254): Production pairing canary (254b r, 3044b GF(p^12), ~2^100 NFS; Ethereum ecPairing).
- [BLS12-381](https://ecdlp.live/curve/bls12-381): Production pairing canary (255b r, 4569b GF(p^12), ~2^124 NFS; Ethereum Consensus).
- [BLS24-509](https://ecdlp.live/curve/bls24-509): Production pairing canary (409b r, 12205b GF(p^24), ~2^185 NFS; High-margin k=24).

## The Vault: Static Public Keys (13 Tracked Keys)
"""

    def test_ecdlp_pairings_parse_ladder_and_filter_feed(self):
        ladder = ep.parse_pairing_ladder(self._sample_llms_txt())
        self.assertEqual(len(ladder), 17)
        self.assertEqual(ladder[0]["curve_id"], "ss-36")
        self.assertEqual(ladder[-1]["curve_id"], "bls24-509")
        by_id = {c["curve_id"]: c for c in ladder}
        self.assertNotIn("ss-68", by_id)
        self.assertNotIn("ss-224", by_id)
        self.assertNotIn("ecdlp-64", by_id)
        self.assertEqual(by_id["bn-128"]["r_bits"], 128)
        self.assertEqual(by_id["bn-128"]["target_field_bits"], 1536)
        self.assertEqual(by_id["bn-128"]["security_bits"], 64)
        self.assertFalse(by_id["bn-128"]["production_canary"])
        self.assertTrue(by_id["bls12-381"]["production_canary"])

        feed_xml = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>ecdlp.live</title>
  <entry>
    <id>tag:ecdlp.live,2026-12-22:proof-3829</id>
    <title>[Record] BN-128 broken by hellkama_eu in 10h 44m 02s (self-reported compute 10h 02m 43s)</title>
    <link href="https://ecdlp.live/proof/3829" rel="alternate" type="text/html" />
    <updated>2026-12-22T10:44:02.584Z</updated>
    <published>2026-12-22T10:44:02.584Z</published>
    <author><name>hellkama_eu</name></author>
    <category term="bn-128" label="BN-128" />
    <summary type="text">Verified proof #3829 on BN-128 (2026-12-22 UTC, drand round #35031412). Handle: hellkama_eu. Elapsed since 00:00 UTC drop: 10h 44m 02s. Self-reported compute: 10h 02m 43s. Solver: Sauna is all you need - writeup: https://hellkama.eu/BN-128. Offline JSON bundle: https://ecdlp.live/api/proof/3829/bundle</summary>
  </entry>
  <entry>
    <id>tag:ecdlp.live,2026-12-22:proof-3825</id>
    <title>MNT4-298 broken by researcher in 9h 10m 00s</title>
    <link href="https://ecdlp.live/proof/3825" rel="alternate" type="text/html" />
    <updated>2026-12-22T09:10:00Z</updated>
    <published>2026-12-22T09:10:00Z</published>
    <author><name>researcher</name></author>
    <category term="mnt4-298" label="MNT4-298" />
    <summary type="text">Verified proof #3825 on MNT4-298 (2026-12-22 UTC, drand round #35031412). Handle: researcher. Elapsed since 00:00 UTC drop: 9h 10m 00s. Offline JSON bundle: https://ecdlp.live/api/proof/3825/bundle</summary>
  </entry>
  <entry>
    <id>tag:ecdlp.live,2026-12-22:proof-3809</id>
    <title>[Record] CP3-240 broken by hellkama_eu in 4m 52.1s (self-reported compute 4m 51.864s)</title>
    <link href="https://ecdlp.live/proof/3809" rel="alternate" type="text/html" />
    <updated>2026-12-22T00:04:52.252Z</updated>
    <published>2026-12-22T00:04:52.252Z</published>
    <author><name>hellkama_eu</name></author>
    <category term="cp3-240" label="CP3-240" />
    <summary type="text">Verified proof #3809 on CP3-240 (2026-12-22 UTC, drand round #35031412). Handle: hellkama_eu. Elapsed since 00:00 UTC drop: 4m 52.1s. Self-reported compute: 4m 51.864s. Solver: Sauna. Offline JSON bundle: https://ecdlp.live/api/proof/3809/bundle</summary>
  </entry>
  <entry>
    <id>tag:ecdlp.live,2026-12-22:proof-3808</id>
    <title>[Record] ECDLP-80 broken by jgajek in 2m 09.6s</title>
    <link href="https://ecdlp.live/proof/3808" rel="alternate" type="text/html" />
    <updated>2026-12-22T00:02:09Z</updated>
    <category term="ecdlp-80" label="ECDLP-80" />
    <summary type="text">Prime curve record must be excluded.</summary>
  </entry>
  <entry>
    <id>tag:ecdlp.live,2026-12-22:proof-3806</id>
    <title>[First Today] SS-128 broken by bffvsentr in 27.1s</title>
    <link href="https://ecdlp.live/proof/3806" rel="alternate" type="text/html" />
    <updated>2026-12-22T00:00:27Z</updated>
    <category term="ss-128" label="SS-128" />
    <summary type="text">Routine sub-64-bit pairing solve must be excluded.</summary>
  </entry>
  <entry>
    <id>tag:ecdlp.live,2026-12-22:proof-3787</id>
    <title>[Record] SS-68 broken by gunnar in 14ms</title>
    <link href="https://ecdlp.live/proof/3787" rel="alternate" type="text/html" />
    <updated>2026-12-22T00:00:01Z</updated>
    <category term="ss-68" label="SS-68" />
    <summary type="text">Auxiliary curve record must be excluded.</summary>
  </entry>
</feed>"""

        events = ep.parse_feed_events(feed_xml, by_id)
        self.assertEqual([e["proof_id"] for e in events], [3829, 3825, 3809])
        bn = events[0]
        self.assertEqual(bn["curve_id"], "bn-128")
        self.assertEqual(bn["event_types"], ["record", "ge_64bit"])
        self.assertEqual(bn["drand_round"], 35031412)
        self.assertEqual(bn["elapsed"], "10h 44m 02s")
        self.assertEqual(bn["self_reported_compute"], "10h 02m 43s")
        self.assertEqual(bn["bundle_url"], "https://ecdlp.live/api/proof/3829/bundle")
        self.assertEqual(events[1]["event_types"], ["ge_64bit"])
        self.assertEqual(events[2]["event_types"], ["record"])

        # Prior events that rolled off the 30-entry feed are preserved across runs
        prior = [{"entry_id": "tag:ecdlp.live,2026-12-19:proof-3100", "proof_id": 3100, "published_at": "2026-12-19T05:00:00Z", "curve_id": "bls12-184"}]
        merged = ep.merge_events(events, prior)
        self.assertEqual([e["proof_id"] for e in merged], [3829, 3825, 3809, 3100])

    def test_ecdlp_pairings_failure_modes_never_emit_empty_ladder_or_zero_breaks(self):
        with self.assertRaises(RuntimeError):
            ep.parse_pairing_ladder("# empty page without pairing section")
        with self.assertRaises(RuntimeError):
            ep.parse_pairing_ladder("## Pairing-Friendly Track\n- [SS-36](https://ecdlp.live/curve/ss-36): k=2 pairing curve (36b r, 76b GF(p^2), 2^18 ops).\n")
        with self.assertRaises(RuntimeError):
            ep.parse_feed_events("<not-xml", {})
        with self.assertRaises(RuntimeError):
            ep.parse_feed_events('<feed xmlns="http://www.w3.org/2005/Atom"></feed>', {})
        # Malformed entries missing required fields must fail loud instead of silently disappearing
        with self.assertRaises(RuntimeError):
            ep.parse_feed_events(
                '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>x</id><title>t</title><updated>2026-12-22T00:00:00Z</updated></entry></feed>',
                {},
            )
        with self.assertRaises(RuntimeError):
            ep.parse_feed_events(
                '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>t</title><updated>2026-12-22T00:00:00Z</updated><category term="bn-128" /></entry></feed>',
                {},
            )
        with self.assertRaises(RuntimeError):
            ep.merge_events([{"curve_id": "bn-128"}], [])

        # When fetch fails and no prior output exists, main() exits non-zero and writes nothing
        with tempfile.TemporaryDirectory() as tmp:
            out_file = os.path.join(tmp, "ecdlp_pairings.json")
            with (
                mock.patch.object(ep, "OUTPUT_PATH", out_file),
                mock.patch.object(ep, "fetch_text", side_effect=OSError("connection refused")),
                mock.patch.object(sys, "argv", ["ecdlp_pairings.py"]),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    ep.main()
            self.assertNotEqual(ctx.exception.code, 0)
            self.assertFalse(os.path.exists(out_file))

        # Unchanged content refreshes last_checked once per UTC day while preserving last_updated
        with tempfile.TemporaryDirectory() as tmp:
            out_file = os.path.join(tmp, "ecdlp_pairings.json")
            sample_feed = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>tag:ecdlp.live,2026-12-22:proof-3829</id>
    <title>[Record] BN-128 broken by hellkama_eu in 10h 44m 02s</title>
    <link href="https://ecdlp.live/proof/3829" rel="alternate" type="text/html" />
    <updated>2026-12-22T10:44:02Z</updated>
    <category term="bn-128" label="BN-128" />
    <summary type="text">Verified proof #3829 on BN-128.</summary>
  </entry>
</feed>"""
            sample_llms = self._sample_llms_txt()
            with (
                mock.patch.object(ep, "OUTPUT_PATH", out_file),
                mock.patch.object(ep, "fetch_text", side_effect=[sample_llms, sample_feed, sample_llms, sample_feed, sample_llms, sample_feed]),
                mock.patch.object(ep, "datetime") as clock,
                mock.patch.object(sys, "argv", ["ecdlp_pairings.py"]),
            ):
                clock.now.return_value = datetime(2026, 12, 22, 6, 0, tzinfo=timezone.utc)
                ep.main()
                with open(out_file, encoding="utf-8") as f:
                    first = json.load(f)
                self.assertEqual(first["metadata"]["last_updated"], "2026-12-22")
                self.assertEqual(first["metadata"]["last_checked"], "2026-12-22T06:00:00Z")

                # Same UTC day: no-op
                clock.now.return_value = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
                ep.main()
                with open(out_file, encoding="utf-8") as f:
                    same_day = json.load(f)
                self.assertEqual(same_day["metadata"]["last_checked"], "2026-12-22T06:00:00Z")

                # Later UTC day with unchanged data: last_checked advances, last_updated preserved
                clock.now.return_value = datetime(2027, 4, 1, 6, 0, tzinfo=timezone.utc)
                ep.main()
                with open(out_file, encoding="utf-8") as f:
                    later_day = json.load(f)
                self.assertEqual(later_day["metadata"]["last_updated"], "2026-12-22")
                self.assertEqual(later_day["metadata"]["last_checked"], "2027-04-01T06:00:00Z")

        # Generic client name only in User-Agent (no email or contact info)
        self.assertEqual(ep.USER_AGENT, "QuantumQanary/2.0")
        self.assertNotIn("@", ep.USER_AGENT)


if __name__ == "__main__":
    unittest.main()
