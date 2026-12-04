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


if __name__ == "__main__":
    unittest.main()
