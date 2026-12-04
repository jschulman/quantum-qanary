"""Tests for normalizers/qday_distance.py (v2 hardware-grounded model)."""

import os
import sys
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "normalizers"))
import qday_distance as qd  # noqa: E402


class QDayDistanceTest(unittest.TestCase):
    def test_factoring_uses_true_bit_length_not_integer_value(self):
        # 21 = 3 x 7 is a 5-bit integer -> log2(5)/log2(2048) = 21.1% (NOT 39.9%)
        factoring_data = {
            "rsa_ladder": [
                {"bits": 4, "value": 15, "status": "achieved"},
                {"bits": 5, "value": 21, "status": "achieved"},
            ],
            "ecdlp_ladder": [
                {"bits": 6, "status": "achieved"},
                {"bits": 15, "status": "claimed"},
            ],
        }
        comp = qd.compute_factoring_component(factoring_data)
        self.assertEqual(comp["current_bits"], 5)
        self.assertEqual(comp["current_value"], 21)
        self.assertEqual(comp["rsa_progress_pct"], 21.1)
        self.assertEqual(comp["ecdlp_current_bits"], 6)
        self.assertEqual(comp["ecdlp_progress_pct"], 32.3)
        self.assertEqual(comp["leading_ladder"], "ECDLP")
        self.assertEqual(comp["progress_pct"], 32.3)

    def test_qday_does_not_collapse_with_calendar_drift(self):
        # Frozen-clock check on an isolated Tier-2 fixture: in 2026, 2029, 2032, and 2035
        # with unchanged Tier-2 hardware, Q-Day must NEVER collapse to 0 or 1 year.
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            fixtures = {
                "data/factoring/records.json": {"rsa_ladder": [{"bits": 5, "value": 21, "status": "achieved"}], "ecdlp_ladder": [{"bits": 6, "status": "achieved"}]},
                "data/hardware/qubit_records.json": {"target_logical_qubits_for_rsa2048": 4000, "milestones": [{"logical_qubits": 96, "date": "2026-01"}]},
                "data/hardware/fault_tolerance.json": {"rungs": [{"status": "achieved", "label": "R1"}, {"status": "achieved", "label": "R2"}, {"status": "partial", "label": "R3"}, {"status": "not_yet", "label": "R4"}, {"status": "not_yet", "label": "R5"}, {"status": "not_yet", "label": "R6"}]},
                "data/hardware/divincenzo.json": {"vendors": [{"name": "VendorA", "assessments": {f"C{i}": {"status": "scalable"} for i in range(1, 6)}}]},
                "data/roadmaps/commitments.json": {"commitments": [{"entity": "IBM", "commitment": "FT", "target_year": 2029, "status": "in_progress"}]},
                "data/funding/investments.json": {"annual": [{"year": 2024, "total": 10.0}, {"year": 2025, "total": 11.2}]},
            }
            for rel, obj in fixtures.items():
                p = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(obj, f)

            for yr in (2026, 2029, 2032, 2035):
                out = qd.compute_all(base_dir=tmp, as_of=datetime(yr, 1, 15, tzinfo=timezone.utc))
                est = out["estimate"]
                self.assertGreaterEqual(est["midpoint_years"], 4.0, f"Collapsed in {yr}: {est}")
                self.assertGreaterEqual(est["low_years"], 2, f"Low bound collapsed in {yr}: {est}")
                self.assertEqual(out["components"]["roadmap_consensus"]["adjustment"], 0.85)

    def test_live_repo_outputs_printed_assumptions_and_divincenzo(self):
        # Validate schema and invariants on production data without brittle vendor hardcoding
        out = qd.compute_all(base_dir=ROOT, as_of=datetime(2026, 12, 3, tzinfo=timezone.utc))
        est = out["estimate"]
        self.assertNotEqual(out["components"]["divincenzo"]["leading_vendor"], "Unknown")
        self.assertGreater(out["components"]["divincenzo"]["core_score"], 0)
        self.assertGreaterEqual(len(est["assumptions"]), 3)
        self.assertIn("neutral_roadmap_mid", est["sensitivity"])
        self.assertLessEqual(est["sensitivity"]["optimistic_roadmap_mid"], est["sensitivity"]["neutral_roadmap_mid"])
        self.assertLessEqual(est["sensitivity"]["neutral_roadmap_mid"], est["sensitivity"]["conservative_roadmap_mid"])

    def test_fault_tolerance_floor_binds_when_other_scores_are_high(self):
        factoring = {"weight": 0.25, "progress_pct": 90.0}
        qubits = {"weight": 0.25, "progress_pct": 90.0}
        error_corr = {"weight": 0.25, "tier": 2, "max_tier": 6, "score": 41.7, "floor_years": 4.0}
        divincenzo = {"weight": 0.10, "progress_pct": 100.0}
        investment = {"weight": 0.05, "progress_pct": 100.0}
        roadmap = {"weight": 0.10, "avg_target_year": 2027, "adjustment": 0.85}

        est = qd.compute_qday_estimate(factoring, qubits, roadmap, error_corr, investment, divincenzo)
        self.assertTrue(est["floor_binding"])
        self.assertEqual(est["midpoint_years"], 4.0)

    def test_sensitivity_ordering_holds_even_with_conservative_roadmap(self):
        factoring = {"weight": 0.25, "progress_pct": 30.0}
        qubits = {"weight": 0.25, "progress_pct": 40.0}
        error_corr = {"weight": 0.25, "tier": 2, "max_tier": 6, "score": 41.7, "floor_years": 4.0}
        divincenzo = {"weight": 0.10, "progress_pct": 80.0}
        investment = {"weight": 0.05, "progress_pct": 50.0}
        roadmap = {"weight": 0.10, "avg_target_year": 2038, "adjustment": 1.15}

        est = qd.compute_qday_estimate(factoring, qubits, roadmap, error_corr, investment, divincenzo)
        s = est["sensitivity"]
        self.assertLessEqual(s["optimistic_roadmap_mid"], s["neutral_roadmap_mid"])
        self.assertLessEqual(s["neutral_roadmap_mid"], s["conservative_roadmap_mid"])


if __name__ == "__main__":
    unittest.main()
