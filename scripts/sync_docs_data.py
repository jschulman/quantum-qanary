#!/usr/bin/env python3
"""
Quantum Qanary - Deterministic data/ -> docs/data/ Sync & Parity Tool

Copies every published JSON artifact from data/ to docs/data/ cleanly, removes
legacy orphan files (such as docs/data/github_pqc/processed/activity.json), and
supports --check for CI drift verification.

Usage:
  python scripts/sync_docs_data.py          # Sync all published JSON files
  python scripts/sync_docs_data.py --check  # Exit non-zero if docs/data/ drifts
"""

import argparse
import filecmp
import os
import shutil
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Canonical mapping: (source relative to data/, destination relative to docs/data/)
SYNC_MAP = [
    ("alerts/status.json", "alerts/status.json"),
    ("composite/qday_distance.json", "composite/qday_distance.json"),
    ("composite/signal_health.json", "composite/signal_health.json"),
    ("factoring/records.json", "factoring/records.json"),
    ("hardware/qubit_records.json", "hardware/qubit_records.json"),
    ("hardware/divincenzo.json", "hardware/divincenzo.json"),
    ("hardware/fault_tolerance.json", "hardware/fault_tolerance.json"),
    ("roadmaps/commitments.json", "roadmaps/commitments.json"),
    ("funding/investments.json", "funding/investments.json"),
    ("adoption/pqc_deployments.json", "adoption/pqc_deployments.json"),
    ("blockchain/pqc_status.json", "blockchain/pqc_status.json"),
    ("insurance/signals.json", "insurance/signals.json"),
    ("milestones/timeline.json", "milestones/timeline.json"),
    ("policy/mandates.json", "policy/mandates.json"),
    ("arxiv/processed/paper_counts.json", "arxiv/paper_counts.json"),
    ("github_pqc/processed/activity.json", "github_pqc/activity.json"),
    ("live_signals/tls_pqc.json", "live_signals/tls_pqc.json"),
    ("live_signals/btc_pq.json", "live_signals/btc_pq.json"),
    ("live_signals/cirg.json", "live_signals/cirg.json"),
    ("live_signals/ecdlp_pairings.json", "live_signals/ecdlp_pairings.json"),
]

# Legacy orphaned paths inside docs/data/ that must not exist
ORPHAN_PATHS = [
    "github_pqc/processed/activity.json",
    "github_pqc/processed",
]


def sync(base_dir=None, check_only=False):
    root = base_dir or BASE_DIR
    data_root = os.path.join(root, "data")
    docs_root = os.path.join(root, "docs", "data")

    drift = []
    copied = 0

    for src_rel, dst_rel in SYNC_MAP:
        src = os.path.join(data_root, src_rel)
        dst = os.path.join(docs_root, dst_rel)
        if not os.path.exists(src):
            drift.append(f"MISSING source: data/{src_rel}")
            continue
        if not os.path.exists(dst) or not filecmp.cmp(src, dst, shallow=False):
            if check_only:
                drift.append(f"OUT OF SYNC: data/{src_rel} -> docs/data/{dst_rel}")
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
                copied += 1

    for orphan_rel in ORPHAN_PATHS:
        orphan = os.path.join(docs_root, orphan_rel)
        if os.path.exists(orphan):
            if check_only:
                drift.append(f"ORPHAN present: docs/data/{orphan_rel}")
            else:
                if os.path.isdir(orphan):
                    shutil.rmtree(orphan, ignore_errors=True)
                else:
                    os.remove(orphan)

    return copied, drift


def main():
    parser = argparse.ArgumentParser(description="Sync data/ JSON files to docs/data/")
    parser.add_argument("--check", action="store_true", help="Check parity without modifying files")
    args = parser.parse_args()

    copied, drift = sync(check_only=args.check)
    if args.check:
        if drift:
            print("docs/data/ parity check FAILED:", file=sys.stderr)
            for item in drift:
                print(f"  - {item}", file=sys.stderr)
            sys.exit(1)
        print(f"docs/data/ parity check OK ({len(SYNC_MAP)} files in sync, 0 orphans).")
        return

    if drift:
        for item in drift:
            print(f"[WARN] {item}", file=sys.stderr)
    print(f"Synced {copied} updated file(s) across {len(SYNC_MAP)} canonical paths.")


if __name__ == "__main__":
    main()
