#!/usr/bin/env python3
"""
Quantum Qanary - Public Bitcoin Post-Quantum BIP & Core Activity Collector

Fetches public Bitcoin BIP headers (BIP-360 P2MR, BIP-361 PQ Migration/Sunset)
from bitcoin/bips on GitHub and searches bitcoin/bitcoin for open PRs referencing
P2MR or BIP-360. Preserves prior output file on failure.

Usage:
  python collectors/btc_pq_status.py
  python collectors/btc_pq_status.py --mock
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_PATH = os.path.join(BASE_DIR, "data", "live_signals", "btc_pq.json")

BIPS = [
    {
        "number": "360",
        "file": "bip-0360.mediawiki",
        "raw_url": "https://raw.githubusercontent.com/bitcoin/bips/master/bip-0360.mediawiki",
        "url": "https://github.com/bitcoin/bips/blob/master/bip-0360.mediawiki",
    },
    {
        "number": "361",
        "file": "bip-0361.mediawiki",
        "raw_url": "https://raw.githubusercontent.com/bitcoin/bips/master/bip-0361.mediawiki",
        "url": "https://github.com/bitcoin/bips/blob/master/bip-0361.mediawiki",
    },
]

CORE_PR_SEARCH_URL = (
    "https://api.github.com/search/issues?"
    + urllib.parse.urlencode({"q": 'repo:bitcoin/bitcoin is:pr is:open in:title ("P2MR" OR "BIP-360" OR "BIP360")', "per_page": 5})
)


def parse_bip_header(text):
    """Extract Title, Status, Version, and Assigned date from a BIP mediawiki preamble."""
    fields = {}
    for line in text.splitlines()[:40]:
        m = re.match(r"^\s*(BIP|Title|Status|Type|Version|Assigned)\s*:\s*(.+?)\s*$", line)
        if m:
            fields[m.group(1).lower()] = m.group(2)
    return {
        "title": fields.get("title", "Unknown"),
        "status": fields.get("status", "Unknown"),
        "version": fields.get("version"),
        "assigned": fields.get("assigned"),
    }


def fetch_text(url, token=None, timeout=20):
    headers = {"User-Agent": "QuantumQanary/2.0"}
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
        headers["Accept"] = "application/vnd.github+json"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def collect_live(token=None, now=None):
    now = now or datetime.now(timezone.utc)
    bip_results = []
    for spec in BIPS:
        text = fetch_text(spec["raw_url"], token=token)
        parsed = parse_bip_header(text)
        bip_results.append({
            "number": spec["number"],
            "title": parsed["title"],
            "status": parsed["status"],
            "version": parsed["version"],
            "assigned": parsed["assigned"],
            "url": spec["url"],
        })

    # Optional Core PR search (non-fatal if GitHub search rate-limited or incomplete)
    core_prs = {"count": None, "open_count": None, "items": []}
    try:
        pr_json = json.loads(fetch_text(CORE_PR_SEARCH_URL, token=token))
        if not isinstance(pr_json, dict) or pr_json.get("incomplete_results") is True:
            raise ValueError("GitHub PR search returned incomplete_results=true")
        total_open = pr_json.get("total_count")
        if not isinstance(total_open, int) or isinstance(total_open, bool) or total_open < 0:
            raise ValueError(f"GitHub PR search missing valid total_count: {total_open!r}")
        items = pr_json.get("items", [])
        core_prs = {
            "count": total_open,
            "open_count": total_open,
            "items": [
                {
                    "number": i.get("number"),
                    "title": i.get("title"),
                    "state": i.get("state"),
                    "url": i.get("html_url"),
                    "updated_at": (i.get("updated_at") or "")[:10],
                }
                for i in items[:5]
            ],
        }
    except Exception as e:
        core_prs["error"] = str(e)

    return {
        "metadata": {
            "source": "bitcoin/bips + bitcoin/bitcoin public GitHub API",
            "last_updated": now.strftime("%Y-%m-%d"),
            "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mock": False,
        },
        "bips": bip_results,
        "bitcoin_core_prs": core_prs,
    }


def generate_mock(now):
    return {
        "metadata": {
            "source": "bitcoin/bips + bitcoin/bitcoin (mock)",
            "last_updated": now.strftime("%Y-%m-%d"),
            "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mock": True,
        },
        "bips": [
            {
                "number": "360",
                "title": "Pay-to-Merkle-Root (P2MR)",
                "status": "Draft",
                "version": "0.12.1",
                "assigned": "2024-12-18",
                "url": BIPS[0]["url"],
            },
            {
                "number": "361",
                "title": "Post Quantum Migration and Legacy Signature Sunset",
                "status": "Draft",
                "version": None,
                "assigned": "2026-02-11",
                "url": BIPS[1]["url"],
            },
        ],
        "bitcoin_core_prs": {"count": 0, "open_count": 0, "items": []},
    }


def main():
    parser = argparse.ArgumentParser(description="Check Bitcoin BIP-360/361 and Core PQ PR status")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    token = os.environ.get("GITHUB_TOKEN")
    try:
        data = generate_mock(now) if args.mock else collect_live(token=token, now=now)
    except Exception as e:
        print(f"[ERROR] btc_pq_status fetch failed: {e}", file=sys.stderr)
        print("Previous btc_pq.json left unchanged.", file=sys.stderr)
        sys.exit(1)

    for b in data["bips"]:
        print(f"  BIP-{b['number']}: {b['status']} ({b['title']})")
    print(f"  bitcoin/bitcoin P2MR/BIP-360 PRs: {data['bitcoin_core_prs'].get('count')}")

    if args.dry_run:
        return

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    if not args.mock and os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as f:
                prior = json.load(f)
            if (
                prior.get("bips") == data["bips"]
                and prior.get("bitcoin_core_prs") == data["bitcoin_core_prs"]
                and not prior.get("metadata", {}).get("mock")
            ):
                print("Bitcoin PQ status unchanged; skipping no-op timestamp write.")
                return
        except (OSError, json.JSONDecodeError):
            pass

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print(f"Wrote {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
