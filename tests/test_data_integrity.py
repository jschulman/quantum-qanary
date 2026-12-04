"""Repository-wide data integrity, docs/data parity, and public-repo hygiene tests."""

import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import sync_docs_data as sdd  # noqa: E402

# Generic public-repository hygiene patterns (never commit local home paths or private keys)
SENSITIVE_PATTERNS = [
    re.compile(r"(?:/home/[a-zA-Z0-9._-]+/|/Users/[a-zA-Z0-9._-]+/|C:\\\\Users\\\\[a-zA-Z0-9._-]+\\\\)"),
    re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-(?:ant|proj)-[A-Za-z0-9_-]{16,})\b"),
]


class DataIntegrityTest(unittest.TestCase):
    def test_all_synced_json_files_parse_cleanly(self):
        for src_rel, _ in sdd.SYNC_MAP:
            path = os.path.join(ROOT, "data", src_rel)
            self.assertTrue(os.path.exists(path), f"Missing canonical source: {path}")
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.assertIsInstance(data, dict)

    def test_no_21_bit_unit_bug_regression(self):
        with open(os.path.join(ROOT, "data", "factoring", "records.json"), encoding="utf-8") as f:
            rec = json.load(f)
        for rung in rec["rsa_ladder"]:
            if rung.get("value") == 21 or "21 = 3" in rung.get("label", ""):
                self.assertEqual(rung["bits"], 5, "Integer 21 must be stored as 5 bits, not 21 bits")
            if rung.get("value") == 15 or "15 = 3" in rung.get("label", ""):
                self.assertEqual(rung["bits"], 4, "Integer 15 must be stored as 4 bits, not 15 bits")

    def test_docs_data_parity_and_no_orphans(self):
        _, drift = sdd.sync(base_dir=ROOT, check_only=True)
        self.assertEqual(drift, [], f"docs/data parity drift: {drift}")

    def test_no_broken_relative_methodology_link_in_docs_html(self):
        with open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn('href="METHODOLOGY.md"', html, "Relative METHODOLOGY.md 404s on GitHub Pages")
        self.assertIn("github.com/jschulman/quantum-qanary/blob/main/METHODOLOGY.md", html)

    def test_no_local_paths_or_secrets_in_tracked_public_files(self):
        roots = ("data", "docs", "collectors", "normalizers", "scripts", "tests", ".github")
        top_files = ("README.md", "METHODOLOGY.md", "requirements.txt")
        paths = [os.path.join(ROOT, f) for f in top_files if os.path.exists(os.path.join(ROOT, f))]
        for folder in roots:
            base = os.path.join(ROOT, folder)
            for dirpath, _, filenames in os.walk(base):
                for fn in filenames:
                    if fn.endswith((".py", ".js", ".html", ".css", ".json", ".md", ".yml", ".yaml")):
                        paths.append(os.path.join(dirpath, fn))

        for fp in paths:
            with open(fp, encoding="utf-8", errors="ignore") as f:
                content = f.read()
            for pat in SENSITIVE_PATTERNS:
                self.assertIsNone(pat.search(content), f"Sensitive pattern {pat.pattern!r} matched in {fp}")

    def test_sensitive_patterns_detect_synthetic_secrets(self):
        # Construct synthetic samples dynamically so the test file itself never trips the scan
        samples = [
            "-----BEGIN " + "PRIVATE KEY-----",
            "-----BEGIN RSA " + "PRIVATE KEY-----",
            "ghp_" + ("A1b2C3d4E5" * 3),
            "github_pat_" + ("11AAbbCCdd_" * 3),
            "sk-ant-" + ("api03_1234567890abcd"),
        ]
        for s in samples:
            self.assertTrue(any(p.search(s) for p in SENSITIVE_PATTERNS), f"Failed to detect synthetic sample: {s}")


if __name__ == "__main__":
    unittest.main()
