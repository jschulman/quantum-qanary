#!/usr/bin/env python3
"""
Quantum Qanary - CIRG (Cryptography Incident Review Group) Public Statement Watcher

Fetches https://cirg.org/ to detect published cryptographic disclosure statements
(e.g., statements/1/, statements/2/, ...), parses each statement's title and date,
and preserves prior output on network error.

Usage:
  python collectors/cirg_watch.py
  python collectors/cirg_watch.py --mock
"""

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_PATH = os.path.join(BASE_DIR, "data", "live_signals", "cirg.json")

CIRG_HOME = "https://cirg.org/"


def fetch_html(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "QuantumQanary/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_statement_links(home_html):
    """Extract sorted unique statement numbers from https://cirg.org/ HTML."""
    matches = re.findall(r'href=["\']/?statements/(\d+)/?["\']', home_html, flags=re.IGNORECASE)
    nums = sorted({int(m) for m in matches})
    return nums


def parse_statement_page(page_html, number, url):
    """Extract clean title and date (if present) from a CIRG statement page."""
    h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, flags=re.IGNORECASE | re.DOTALL)
    title_m = re.search(r"<title[^>]*>(.*?)</title>", page_html, flags=re.IGNORECASE | re.DOTALL)
    raw_title = (h1_m.group(1) if h1_m else (title_m.group(1) if title_m else f"CIRG Statement {number}"))
    clean_title = re.sub(r"<[^>]+>", "", raw_title)
    clean_title = html.unescape(re.sub(r"\s+", " ", clean_title)).strip()

    # Strip style/script blocks before searching for date near the top of the body
    body = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", page_html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", body)
    text = html.unescape(re.sub(r"\s+", " ", text))
    date_m = re.search(
        r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+20\d{2}|\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+20\d{2}|20\d{2}-\d{2}-\d{2})\b",
        text[:3000],
    )
    return {
        "number": number,
        "title": clean_title,
        "date": date_m.group(1) if date_m else None,
        "url": url,
    }


def collect_live(now=None, prior_statements=None):
    now = now or datetime.now(timezone.utc)
    prior_by_num = {int(s["number"]): s for s in (prior_statements or []) if isinstance(s, dict) and "number" in s}
    home_html = fetch_html(CIRG_HOME)
    if "cryptography incident review group" not in home_html.lower():
        raise RuntimeError("Unexpected cirg.org HTML (missing expected page header)")
    nums = parse_statement_links(home_html)
    if not nums and prior_by_num:
        raise RuntimeError(f"cirg.org returned 0 statements vs prior {len(prior_by_num)}; refusing to overwrite")

    statements = []
    fresh_ok = 0
    for n in nums:
        url = f"https://cirg.org/statements/{n}/"
        try:
            page_html = fetch_html(url)
            statements.append(parse_statement_page(page_html, n, url))
            fresh_ok += 1
        except Exception as e:
            if n in prior_by_num:
                preserved = dict(prior_by_num[n])
                preserved["stale_fetch_error"] = str(e)
                statements.append(preserved)
            else:
                raise RuntimeError(f"Failed to fetch new CIRG statement #{n}: {e}") from e

    if nums and fresh_ok == 0:
        raise RuntimeError("All CIRG statement page fetches failed; preserving prior snapshot")

    return {
        "metadata": {
            "source": "https://cirg.org/",
            "last_updated": now.strftime("%Y-%m-%d"),
            "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mock": False,
        },
        "statement_count": len(statements),
        "latest": statements[-1] if statements else None,
        "statements": statements,
    }


def generate_mock(now):
    stmt1 = {
        "number": 1,
        "title": "Statement on Quantum Quasi-Polynomial Attacks on Structured Lattices",
        "date": "November 30, 2026",
        "url": "https://cirg.org/statements/1/",
    }
    return {
        "metadata": {
            "source": "https://cirg.org/ (mock)",
            "last_updated": now.strftime("%Y-%m-%d"),
            "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mock": True,
        },
        "statement_count": 1,
        "latest": stmt1,
        "statements": [stmt1],
    }


def main():
    parser = argparse.ArgumentParser(description="Check Cryptography Incident Review Group statements")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    prior_statements = []
    if not args.mock and os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as f:
                prior_statements = json.load(f).get("statements", [])
        except (OSError, ValueError, json.JSONDecodeError):
            prior_statements = []

    try:
        data = generate_mock(now) if args.mock else collect_live(now=now, prior_statements=prior_statements)
    except Exception as e:
        print(f"[ERROR] cirg_watch fetch failed: {e}", file=sys.stderr)
        print("Previous cirg.json left unchanged.", file=sys.stderr)
        sys.exit(1)

    print(f"  CIRG published statements: {data['statement_count']}")
    if data["latest"]:
        print(f"  Latest: #{data['latest']['number']} — {data['latest']['title']} ({data['latest'].get('date')})")

    if args.dry_run:
        return

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    if not args.mock and os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as f:
                prior = json.load(f)
            if (
                prior.get("statement_count") == data["statement_count"]
                and prior.get("statements") == data["statements"]
                and not prior.get("metadata", {}).get("mock")
            ):
                print("CIRG statements unchanged; skipping no-op timestamp write.")
                return
        except (OSError, json.JSONDecodeError):
            pass

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print(f"Wrote {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
