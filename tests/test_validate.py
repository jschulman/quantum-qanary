"""Tests for normalizers/validate.py and scripts/build_agent_surface.py."""

import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_module(name, rel_path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel_path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


val = _load_module("qq_validate", "normalizers/validate.py")
bas = _load_module("qq_build_agent_surface", "scripts/build_agent_surface.py")


def _write_fixed_fixture(root):
    files = {
        "data/arxiv/processed/paper_counts.json": {
            "metadata": {"source": "arxiv API", "last_updated": "2026-12-18", "mock": False},
            "aggregate": [{"date": f"2026-{m:02d}", "total": 10 + m} for m in range(1, 13)],
        },
        "data/github_pqc/processed/activity.json": {
            "metadata": {"source": "GitHub API", "last_updated": "2026-12-18", "mock": False},
            "repos": [{"name": "liboqs", "stars": 2500}],
            "topic_stats": {"post-quantum": {"total_count": 400}},
        },
        "data/live_signals/tls_pqc.json": {
            "metadata": {"last_updated": "2026-12-04", "mock": False},
            "targets": [{"host": "cloudflare.com", "status": "ok"}],
        },
        "data/live_signals/btc_pq.json": {
            "metadata": {"last_updated": "2026-12-09", "mock": False},
            "bips": [{"number": "360", "status": "Draft"}],
        },
        "data/live_signals/cirg.json": {
            "metadata": {"last_updated": "2026-12-04", "mock": False},
            "statement_count": 1,
        },
        "data/live_signals/ecdlp_pairings.json": {
            "metadata": {"last_updated": "2026-12-18", "checked_at": "2026-12-18T12:00:00Z", "last_checked": "2026-12-18T12:00:00Z", "mock": False},
            "ladder_count": 17,
            "ladder": [{"curve_id": f"curve-{i}", "name": f"Curve-{i}"} for i in range(17)],
            "event_count": 1,
            "events": [{"proof_id": 3829, "curve_id": "bn-128"}],
        },
        "data/alerts/status.json": {
            "metadata": {"last_updated": "2026-12-04", "last_checked": "2026-12-19T06:00:00Z", "computed_level": "ORANGE"},
            "current_level": "ORANGE",
            "tracks": {
                "quantum": {"level": "YELLOW"},
                "ai_classical": {"level": "ORANGE"},
                "policy": {"level": "ORANGE"},
            },
            "triggered": [],
        },
        "data/composite/qday_distance.json": {
            "metadata": {"last_updated": "2026-12-18"},
            "estimate": {"low_years": 4, "high_years": 8, "midpoint_years": 6.3},
            "post_ai_horizon": {"label": "Months to Quarters", "target_date": "2030-12-31"},
            "components": {},
        },
        "data/hardware/fault_tolerance.json": {
            "rungs": [{"rung": 1, "label": "R1", "status": "achieved", "date": "2024-12"}],
        },
    }
    for rel, obj in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f)


class ValidateSignalHealthTest(unittest.TestCase):
    def test_fixed_fixture_passes_and_separates_checked_from_observed(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            health = val.validate(
                base_dir=tmp,
                as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
            )
            self.assertTrue(health["ok"])
            self.assertEqual(health["gate"], "pass")
            self.assertEqual(health["scored_failures"], [])
            self.assertTrue(health["last_checked"].endswith("Z"))
            self.assertEqual(health["last_observed"], "2026-12-18")
            self.assertEqual(health["signals"]["alerts"]["last_observed"], "2026-12-04")
            self.assertEqual(health["signals"]["alerts"]["last_checked"], "2026-12-19T06:00:00Z")

    def test_arxiv_freshness_is_judged_on_the_last_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            p = os.path.join(tmp, "data", "arxiv", "processed", "paper_counts.json")
            with open(p) as f:
                data = json.load(f)

            def arxiv(**meta):
                data["metadata"].update(meta)
                with open(p, "w") as f:
                    json.dump(data, f)
                health = val.validate(base_dir=tmp, as_of=datetime(2026, 12, 28, 6, 0, tzinfo=timezone.utc))
                return health["signals"]["arxiv"]

            # Counts last changed ten days ago, but the collector checked today.
            quiet = arxiv(last_checked="2026-12-28T06:00:00Z")
            self.assertTrue(quiet["ok"], quiet["reason"])
            self.assertEqual(quiet["last_checked"], "2026-12-28T06:00:00Z")
            # No successful check in four days: the collector is not running.
            dead = arxiv(last_checked="2026-12-24T06:00:00Z")
            self.assertFalse(dead["checks"]["fresh"])

    def test_all_zero_arxiv_fails_zero_collapse_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            p = os.path.join(tmp, "data", "arxiv", "processed", "paper_counts.json")
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            for row in data["aggregate"]:
                row["total"] = 0
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f)

            health = val.validate(base_dir=tmp, as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
            self.assertFalse(health["ok"])
            self.assertIn("arxiv", health["scored_failures"])
            self.assertFalse(health["signals"]["arxiv"]["checks"]["has_nonzero"])

    def test_mock_true_or_missing_mock_flag_fails_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            p = os.path.join(tmp, "data", "github_pqc", "processed", "activity.json")
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            del data["metadata"]["mock"]
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f)

            health = val.validate(base_dir=tmp, as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
            self.assertFalse(health["ok"])
            self.assertIn("github_pqc", health["scored_failures"])
            self.assertFalse(health["signals"]["github_pqc"]["checks"]["not_mock"])

    def test_malformed_fields_fail_gracefully_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            cirg_p = os.path.join(tmp, "data", "live_signals", "cirg.json")
            with open(cirg_p, "w", encoding="utf-8") as f:
                json.dump({"metadata": {"last_updated": "2026-12-04", "mock": False}, "statement_count": "bad"}, f)
            qday_p = os.path.join(tmp, "data", "composite", "qday_distance.json")
            with open(qday_p, "w", encoding="utf-8") as f:
                json.dump({"metadata": {"last_updated": "2026-12-18"}, "estimate": {"midpoint_years": True}}, f)

            health = val.validate(base_dir=tmp, as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
            self.assertFalse(health["ok"])
            self.assertIn("cirg_watch", health["scored_failures"])
            self.assertIn("qday_distance", health["scored_failures"])

    def test_recorded_collector_failure_marks_signal_failed_without_collapsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            health = val.validate(
                base_dir=tmp,
                as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
                failed_collectors=["arxiv"],
            )
            self.assertFalse(health["ok"])
            self.assertIn("arxiv", health["collector_failures"])
            self.assertFalse(health["signals"]["arxiv"]["ok"])
            self.assertTrue(health["signals"]["tls_pqc"]["ok"])

    def test_empty_or_failed_ecdlp_pairings_fails_health_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            ep_path = os.path.join(tmp, "data", "live_signals", "ecdlp_pairings.json")
            with open(ep_path, "w", encoding="utf-8") as f:
                json.dump({"metadata": {"last_updated": "2026-12-22", "mock": False}, "ladder_count": 0, "ladder": [], "events": []}, f)
            health = val.validate(base_dir=tmp, as_of=datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc))
            self.assertFalse(health["ok"])
            self.assertIn("ecdlp_pairings", health["scored_failures"])
            self.assertFalse(health["signals"]["ecdlp_pairings"]["checks"]["has_nonzero"])

    def test_ecdlp_pairings_freshness_uses_last_checked_even_when_content_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            ep_path = os.path.join(tmp, "data", "live_signals", "ecdlp_pairings.json")
            with open(ep_path, encoding="utf-8") as f:
                ep_doc = json.load(f)
            # Content last changed >100 days ago, but collector checked successfully today
            ep_doc["metadata"]["last_updated"] = "2026-08-01"
            ep_doc["metadata"]["last_checked"] = "2026-12-19T06:00:00Z"
            ep_doc["metadata"]["checked_at"] = "2026-12-19T06:00:00Z"
            with open(ep_path, "w", encoding="utf-8") as f:
                json.dump(ep_doc, f)
            health = val.validate(base_dir=tmp, as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
            self.assertTrue(health["signals"]["ecdlp_pairings"]["ok"])
            self.assertEqual(health["signals"]["ecdlp_pairings"]["last_observed"], "2026-08-01")
            self.assertEqual(health["signals"]["ecdlp_pairings"]["last_checked"], "2026-12-19T06:00:00Z")


class AgentSurfaceTest(unittest.TestCase):
    def test_build_agent_surface_emits_schema_v1_and_handles_missing_health_honestly(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_fixed_fixture(tmp)
            os.makedirs(os.path.join(tmp, "docs"), exist_ok=True)
            # Without signal_health.json, health status must be 'unknown', never 'healthy'
            bas.build(base_dir=tmp, as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
            with open(os.path.join(tmp, "docs", "v1", "quantum.json"), encoding="utf-8") as f:
                payload_no_health = json.load(f)
            self.assertEqual(payload_no_health["provenance"]["health"]["status"], "unknown")

            # With valid signal_health.json, health status is 'healthy'
            h = val.validate(base_dir=tmp, as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
            val.save_health(h, base_dir=tmp)
            bas.build(base_dir=tmp, as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
            with open(os.path.join(tmp, "docs", "v1", "quantum.json"), encoding="utf-8") as f:
                payload = json.load(f)
            self.assertEqual(payload["schema_version"], "1.0")
            self.assertEqual(payload["canonical_url"], "https://jayschulman.com/canaries/quantum")
            self.assertEqual(payload["data_url"], "https://jayschulman.com/canaries/v1/quantum.json")
            self.assertEqual(payload["provenance"]["health"]["status"], "healthy")


if __name__ == "__main__":
    unittest.main()
