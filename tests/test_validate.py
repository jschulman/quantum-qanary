"""Tests for normalizers/validate.py and scripts/build_agent_surface.py."""

import importlib.util
import json
import os
import shutil
import sys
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


class ValidateSignalHealthTest(unittest.TestCase):
    def _copy_data(self, tmp):
        shutil.copytree(os.path.join(ROOT, "data"), os.path.join(tmp, "data"))

    def test_live_repo_health_passes_and_separates_checked_from_observed(self):
        health = val.validate(
            base_dir=ROOT,
            as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
        )
        self.assertTrue(health["ok"])
        self.assertEqual(health["gate"], "pass")
        self.assertEqual(health["scored_failures"], [])
        self.assertTrue(health["last_checked"].endswith("Z"))
        self.assertIsNotNone(health["last_observed"])
        for key in ("arxiv", "github_pqc", "tls_pqc", "btc_pq_status", "cirg_watch", "alerts", "qday_distance"):
            self.assertIn(key, health["signals"])
            sig = health["signals"][key]
            self.assertTrue(sig["ok"], f"Expected {key} ok, got {sig}")
            self.assertIn("last_checked", sig)
            self.assertIn("last_observed", sig)
            self.assertFalse(sig.get("mock", False))

    def test_all_zero_arxiv_fails_zero_collapse_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._copy_data(tmp)
            p = os.path.join(tmp, "data", "arxiv", "processed", "paper_counts.json")
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            for row in data["aggregate"]:
                row["total"] = 0
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f)

            health = val.validate(
                base_dir=tmp,
                as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
            )
            self.assertFalse(health["ok"])
            self.assertEqual(health["gate"], "FAIL")
            self.assertIn("arxiv", health["scored_failures"])
            self.assertFalse(health["signals"]["arxiv"]["checks"]["has_nonzero"])

    def test_mock_flag_true_fails_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._copy_data(tmp)
            p = os.path.join(tmp, "data", "github_pqc", "processed", "activity.json")
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            data["metadata"]["mock"] = True
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f)

            health = val.validate(
                base_dir=tmp,
                as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
            )
            self.assertFalse(health["ok"])
            self.assertIn("github_pqc", health["scored_failures"])
            self.assertFalse(health["signals"]["github_pqc"]["checks"]["not_mock"])

    def test_recorded_collector_failure_marks_signal_failed_without_collapsing(self):
        health = val.validate(
            base_dir=ROOT,
            as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc),
            failed_collectors=["arxiv"],
        )
        self.assertFalse(health["ok"])
        self.assertEqual(health["gate"], "FAIL")
        self.assertIn("arxiv", health["collector_failures"])
        self.assertIn("arxiv", health["scored_failures"])
        self.assertFalse(health["signals"]["arxiv"]["ok"])
        # Other collectors stay healthy in the same report
        self.assertTrue(health["signals"]["tls_pqc"]["ok"])
        self.assertTrue(health["signals"]["cirg_watch"]["ok"])


class AgentSurfaceTest(unittest.TestCase):
    def test_build_agent_surface_emits_schema_v1_and_canonical_urls(self):

        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(os.path.join(ROOT, "data"), os.path.join(tmp, "data"))
            os.makedirs(os.path.join(tmp, "docs"), exist_ok=True)
            bas.build(base_dir=tmp, as_of=datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))

            llms_path = os.path.join(tmp, "docs", "llms.txt")
            v1_json_path = os.path.join(tmp, "docs", "v1", "quantum.json")
            v1_md_path = os.path.join(tmp, "docs", "v1", "quantum.md")
            for p in (llms_path, v1_json_path, v1_md_path):
                self.assertTrue(os.path.exists(p), f"Missing generated file: {p}")

            with open(v1_json_path, encoding="utf-8") as f:
                payload = json.load(f)
            self.assertEqual(payload["schema_version"], "1.0")
            self.assertEqual(payload["id"], "quantum")
            self.assertEqual(payload["canonical_url"], "https://jayschulman.com/canaries/quantum")
            self.assertEqual(payload["data_url"], "https://jayschulman.com/canaries/v1/quantum.json")
            self.assertEqual(payload["markdown_url"], "https://jayschulman.com/canaries/v1/quantum.md")
            self.assertEqual(payload["source_repo"], "https://github.com/jschulman/quantum-qanary")
            self.assertIn("headline", payload)
            self.assertIn("provenance", payload)
            self.assertIn("data", payload)

            with open(llms_path, encoding="utf-8") as f:
                llms_txt = f.read()
            self.assertIn("https://jayschulman.com/canaries/quantum", llms_txt)
            self.assertIn("https://jayschulman.com/canaries/v1/quantum.json", llms_txt)

            with open(v1_md_path, encoding="utf-8") as f:
                md_txt = f.read()
            self.assertIn("canonical_url: https://jayschulman.com/canaries/quantum", md_txt)
            self.assertIn("https://jayschulman.com/canaries/v1/quantum.json", md_txt)


if __name__ == "__main__":
    unittest.main()
