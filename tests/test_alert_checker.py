"""Tests for collectors/alert_checker.py (v2 multi-track alert engine)."""

import os
import sys
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "collectors"))
import alert_checker as ac  # noqa: E402


class AlertCheckerTest(unittest.TestCase):
    def test_logical_qubit_orange_threshold_is_100(self):
        hw_96 = {"target_logical_qubits_for_rsa2048": 4000, "milestones": [{"logical_qubits": 96, "date": "2026-01"}]}
        hw_100 = {"target_logical_qubits_for_rsa2048": 4000, "milestones": [{"logical_qubits": 100, "date": "2027-01"}]}

        t96 = ac.check_hardware_milestones(hw_96)
        t100 = ac.check_hardware_milestones(hw_100)
        self.assertEqual(ac.max_alert_level(t96), "YELLOW")
        self.assertEqual(ac.max_alert_level(t100), "ORANGE")

    def test_ionq_2027_does_not_auto_fire_quantum_orange_in_2027(self):
        # Frozen clock on 2027-01-02 against an isolated fixture with IonQ target_year=2027:
        # reaching a vendor roadmap date must never auto-escalate quantum to ORANGE.
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            for sub, obj in (
                ("data/alerts/status.json", {"baseline_events": [], "override": None}),
                ("data/factoring/records.json", {"rsa_ladder": [{"bits": 5, "status": "achieved"}], "ecdlp_ladder": [], "ai_cryptanalysis": []}),
                ("data/hardware/qubit_records.json", {"target_logical_qubits_for_rsa2048": 4000, "milestones": [{"logical_qubits": 96, "date": "2026-01"}]}),
                ("data/hardware/fault_tolerance.json", {"rungs": [{"status": "achieved"}, {"status": "achieved"}, {"status": "partial"}]}),
                ("data/roadmaps/commitments.json", {"commitments": [{"entity": "IonQ", "commitment": "FT 10k", "target_year": 2027, "status": "in_progress"}]}),
                ("data/insurance/signals.json", {"status": "no_requirements", "events": []}),
                ("data/policy/mandates.json", {"mandates": []}),
            ):
                p = os.path.join(tmp, sub)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(obj, f)
            out = ac.evaluate_alerts(base_dir=tmp, as_of=datetime(2027, 1, 2, tzinfo=timezone.utc))
            self.assertEqual(out["tracks"]["quantum"]["level"], "YELLOW")

    def test_ai_cryptanalysis_rules_respect_evidentiary_tiers(self):
        # Tier 3 preprint and Tier 4 commentary must NEVER trigger alerts
        low_tier = {
            "ai_cryptanalysis": [
                {"label": "Preprint", "evidence_tier": "preprint", "impact_scope": "deployed_asymptotic", "deployed_target": True, "practical_break": False},
                {"label": "Tweet", "evidence_tier": "commentary", "impact_scope": "deployed_advisory", "deployed_target": True, "practical_break": True},
            ]
        }
        self.assertEqual(ac.check_ai_cryptanalysis_milestones(low_tier), [])

        # Tier 1 candidate break -> YELLOW
        cand = {
            "ai_cryptanalysis": [
                {"label": "HAWK-256", "evidence_tier": "confirmed_break", "impact_scope": "standardization_candidate", "deployed_target": False, "practical_break": True},
            ]
        }
        self.assertEqual(ac.max_alert_level(ac.check_ai_cryptanalysis_milestones(cand)), "YELLOW")

        # Tier 1 official advisory / review group on deployed target -> ORANGE
        adv = {
            "ai_cryptanalysis": [
                {"label": "CIRG 1", "evidence_tier": "review_group", "impact_scope": "deployed_asymptotic", "deployed_target": True, "practical_break": False},
            ]
        }
        self.assertEqual(ac.max_alert_level(ac.check_ai_cryptanalysis_milestones(adv)), "ORANGE")

        # Tier 1 practical deployed break -> RED
        brk = {
            "ai_cryptanalysis": [
                {"label": "secp256k1 break", "evidence_tier": "confirmed_break", "impact_scope": "deployed_practical", "deployed_target": True, "practical_break": True},
            ]
        }
        self.assertEqual(ac.max_alert_level(ac.check_ai_cryptanalysis_milestones(brk)), "RED")

    def test_live_repo_tracks_satisfy_schema_and_invariants(self):
        # Production-data check validates schema & monotonicity only — never hardcoded levels
        # that would block scheduled CI commits when a legitimate real-world alert escalates.
        out = ac.evaluate_alerts(base_dir=ROOT, as_of=datetime(2026, 12, 3, tzinfo=timezone.utc))
        for track in ("quantum", "ai_classical", "policy"):
            self.assertIn(track, out["tracks"])
            self.assertIn(out["tracks"][track]["level"], ac.ALERT_LEVELS)
        expected_max = max(
            (out["tracks"][k]["level"] for k in ("quantum", "ai_classical", "policy")),
            key=ac.level_index,
        )
        self.assertEqual(out["metadata"]["computed_level"], expected_max)
        if not out.get("override"):
            self.assertEqual(out["current_level"], expected_max)
        self.assertTrue(out["metadata"]["last_checked"].endswith("Z"))

    def test_unchanged_alerts_publish_a_fresh_check_each_utc_day(self):
        import json
        import shutil
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(ac, "BASE_DIR", tmp),
            patch.object(ac, "datetime") as clock,
            patch.object(sys, "argv", ["alert_checker.py"]),
            patch("builtins.print"),
        ):
            # Hold the signal inputs fixed and exercise the actual CLI write path.
            shutil.copytree(Path(ROOT) / "data", Path(tmp) / "data")
            status = Path(tmp) / "data/alerts/status.json"
            status.write_text('{"baseline_events": []}', encoding="utf-8")
            clock.now.return_value = datetime(2026, 12, 4, 7, tzinfo=timezone.utc)
            ac.main()
            before = json.loads(status.read_text(encoding="utf-8"))
            self.assertEqual(before["metadata"]["last_updated"], "2026-12-04")
            self.assertEqual(before["metadata"]["last_checked"], "2026-12-04T07:00:00Z")

            # On a later UTC day with no trigger/level change, last_checked advances
            # while last_updated preserves the actual transition date.
            clock.now.return_value = datetime(2026, 12, 18, 7, tzinfo=timezone.utc)
            ac.main()
            after = json.loads(status.read_text(encoding="utf-8"))
            self.assertEqual(after["metadata"]["last_updated"], "2026-12-04")
            self.assertEqual(after["metadata"]["last_checked"], "2026-12-18T07:00:00Z")
            before["metadata"].update(last_checked="2026-12-18T07:00:00Z")
            self.assertEqual(after, before)

            # Same UTC day re-check is a no-op.
            clock.now.return_value = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)
            ac.main()
            self.assertEqual(json.loads(status.read_text(encoding="utf-8")), after)

    def test_tracks_flip_back_to_yellow_when_orange_evidence_removed(self):
        # Proves alerts are computed (no sticky one-way latch) using a 100% isolated fixture
        # so future production data escalations can never break CI.
        import json
        import tempfile

        def write_fixture(root, ai_tier, enforceable, cirg_count):
            files = {
                "data/alerts/status.json": {
                    "baseline_events": [
                        {"date": "2024-08", "track": "policy", "event": "NIST standards", "level": "YELLOW"}
                    ],
                    "override": None,
                    "triggered": [
                        {"date": "2026-12-02", "track": "ai_classical", "event": "Old sticky ORANGE", "level": "ORANGE"}
                    ],
                },
                "data/factoring/records.json": {
                    "rsa_ladder": [{"bits": 5, "status": "achieved"}],
                    "ecdlp_ladder": [{"bits": 6, "status": "achieved"}],
                    "ai_cryptanalysis": [
                        {"label": "HAWK-256", "evidence_tier": "confirmed_break", "impact_scope": "standardization_candidate", "deployed_target": False, "practical_break": True},
                        {"label": "CIRG #1", "evidence_tier": ai_tier, "impact_scope": "deployed_asymptotic", "deployed_target": True, "practical_break": False},
                    ],
                },
                "data/hardware/qubit_records.json": {"target_logical_qubits_for_rsa2048": 4000, "milestones": [{"logical_qubits": 96, "date": "2026-01"}]},
                "data/hardware/fault_tolerance.json": {"rungs": [{"status": "achieved"}, {"status": "achieved"}, {"status": "partial"}]},
                "data/insurance/signals.json": {"status": "no_requirements", "events": []},
                "data/policy/mandates.json": {
                    "mandates": [{"jurisdiction": "US", "instrument": "EO 14412", "enforceable": enforceable, "enforcement_deadlines": [{"deadline": "2030-12-31"}]}]
                },
                "data/live_signals/tls_pqc.json": {"targets": [{"host": "cloudflare.com", "status": "ok", "x25519_fallback_accepted": True}]},
                "data/live_signals/btc_pq.json": {"bips": [{"number": "360", "status": "Draft"}]},
                "data/live_signals/cirg.json": {"statement_count": cirg_count, "statements": []},
            }
            for rel, obj in files.items():
                p = os.path.join(root, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(obj, f)

        with tempfile.TemporaryDirectory() as tmp:
            write_fixture(tmp, ai_tier="review_group", enforceable=True, cirg_count=1)
            out_orange = ac.evaluate_alerts(base_dir=tmp, as_of=datetime(2026, 12, 3, tzinfo=timezone.utc))
            self.assertEqual(out_orange["tracks"]["ai_classical"]["level"], "ORANGE")
            self.assertEqual(out_orange["tracks"]["policy"]["level"], "ORANGE")

            write_fixture(tmp, ai_tier="preprint", enforceable=False, cirg_count=0)
            out_yellow = ac.evaluate_alerts(base_dir=tmp, as_of=datetime(2026, 12, 3, tzinfo=timezone.utc))
            self.assertEqual(out_yellow["tracks"]["ai_classical"]["level"], "YELLOW")
            self.assertEqual(out_yellow["tracks"]["policy"]["level"], "YELLOW")
            self.assertEqual(out_yellow["tracks"]["quantum"]["level"], "YELLOW")
            self.assertEqual(out_yellow["current_level"], "YELLOW")

    def test_live_signal_edge_cases_do_not_false_trigger(self):
        # Transient TLS fallback failure (None) must NOT trigger ORANGE; explicit False DOES
        tls_unknown = {"targets": [{"host": "cloudflare.com", "status": "ok", "x25519_fallback_accepted": None}]}
        self.assertEqual(ac.check_live_signals(tls_data=tls_unknown), [])
        tls_dropped = {"targets": [{"host": "cloudflare.com", "status": "ok", "x25519_fallback_accepted": False}]}
        self.assertEqual(ac.max_alert_level(ac.check_live_signals(tls_data=tls_dropped)), "ORANGE")

        # Withdrawn/Rejected BIPs must NOT trigger ORANGE; Proposed DOES
        btc_withdrawn = {"bips": [{"number": "360", "status": "Withdrawn"}, {"number": "361", "status": "Rejected"}]}
        self.assertEqual(ac.check_live_signals(btc_data=btc_withdrawn), [])
        btc_proposed = {"bips": [{"number": "360", "status": "Proposed"}]}
        self.assertEqual(ac.max_alert_level(ac.check_live_signals(btc_data=btc_proposed)), "ORANGE")

        # New uncurated CIRG statement fires ORANGE
        cirg_new = {"statement_count": 2, "latest": {"number": 2, "title": "New finding", "url": "https://cirg.org/statements/2/"}}
        fact = {"ai_cryptanalysis": [{"evidence_tier": "review_group"}]}
        self.assertEqual(ac.max_alert_level(ac.check_live_signals(cirg_data=cirg_new, factoring_data=fact)), "ORANGE")

    def test_bn128_entry_is_non_triggering_tier3_evidence(self):
        rec = ac.load_json("data/factoring/records.json", base_dir=ROOT)
        bn_entries = [e for e in rec.get("ai_cryptanalysis", []) if e.get("id") == "ecdlp-live-bn128-2026-12"]
        self.assertEqual(len(bn_entries), 1)
        entry = bn_entries[0]
        self.assertEqual(entry["evidence_tier"], "preprint")
        self.assertFalse(entry["deployed_target"])
        self.assertEqual(ac.check_ai_cryptanalysis_milestones({"ai_cryptanalysis": [entry]}), [])


if __name__ == "__main__":
    unittest.main()
