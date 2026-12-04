#!/usr/bin/env python3
"""
Quantum Qanary - GitHub PQC Activity Collector (v2 Hardened)

Tracks GitHub activity for post-quantum cryptography libraries and repositories:
  - open-quantum-safe/liboqs
  - pq-crystals/kyber
  - pq-crystals/dilithium
  - Topic search: "post-quantum-cryptography"

Hardening (v2):
  - Explicit urllib.error import and fail-loud FetchError (never overwrites live
    data with zeros on rate-limit or network failures).
  - Exact integer calendar-month arithmetic with non-overlapping inclusive dates
    (YYYY-MM-01..YYYY-MM-{last_day}) so 1st-of-month repos are never double-counted.
  - Closed-month caching: reuses stored counts for months older than previous month,
    cutting weekly GitHub Search API calls from 38 down to 4.
  - Preserves existing activity.json if live counts are unchanged.

Usage:
  python collectors/github_pqc.py
  python collectors/github_pqc.py --mock
  python collectors/github_pqc.py --token ghp_xxx
"""

import argparse
import calendar
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_DIR = os.path.join(BASE_DIR, "data", "github_pqc", "processed")
RAW_DIR = os.path.join(BASE_DIR, "data", "github_pqc", "raw")

GITHUB_API_BASE = "https://api.github.com"

TRACKED_REPOS = [
    "open-quantum-safe/liboqs",
    "pq-crystals/kyber",
    "pq-crystals/dilithium",
]

TOPIC_QUERY = "post-quantum-cryptography"
# Increment whenever monthly query boundaries change so stale overlapping caches refresh once
CACHE_SCHEMA_VERSION = 2


class FetchError(Exception):
    """Raised when GitHub API cannot be queried cleanly; never write zeros."""


def generate_month_range(years_back=3, today=None):
    """Generate exactly years_back * 12 ascending (year, month) tuples ending at today's month."""
    ref = today or datetime.now(timezone.utc)
    total_months = years_back * 12
    current_serial = ref.year * 12 + (ref.month - 1)
    months = []
    for offset in range(total_months - 1, -1, -1):
        serial = current_serial - offset
        year, month0 = divmod(serial, 12)
        months.append((year, month0 + 1))
    return months


def month_is_open(year, month, today):
    """True for current month and previous month."""
    serial = year * 12 + (month - 1)
    current = today.year * 12 + (today.month - 1)
    return serial >= current - 1


def load_stored_monthly(path):
    """Load {YYYY-MM: new_repos} from the previous valid v2 snapshot.

    Snapshots written before CACHE_SCHEMA_VERSION (which used overlapping inclusive
    month bounds) return {} so historical counts refresh once cleanly.
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    meta = data.get("metadata", {})
    if meta.get("mock") or meta.get("cache_schema_version") != CACHE_SCHEMA_VERSION:
        return {}
    stored = {}
    for row in data.get("monthly_activity", []):
        d = row.get("date")
        c = row.get("new_repos")
        if isinstance(d, str) and isinstance(c, int) and not isinstance(c, bool) and c >= 0:
            stored[d] = c
    return stored


def github_request(path, token=None, params=None):
    """Make a request to the GitHub REST API; raises FetchError on failure."""
    url = f"{GITHUB_API_BASE}{path}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "QuantumQanary/2.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            remaining = response.headers.get("X-RateLimit-Remaining", "?")
            reset_time = response.headers.get("X-RateLimit-Reset", "")
            data = json.loads(response.read().decode("utf-8"))
            if remaining != "?" and int(remaining) < 5 and reset_time:
                wait_seconds = min(65, max(0, int(reset_time) - int(time.time())) + 1)
                print(f"  [RATE LIMIT] {remaining} remaining; sleeping {wait_seconds}s", file=sys.stderr)
                time.sleep(wait_seconds)
            return data
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        raise FetchError(f"GitHub API HTTP {e.code} on {path}: {body[:200]}") from e
    except Exception as e:
        raise FetchError(f"GitHub request failed on {path}: {e}") from e


def fetch_repo_info(repo_full_name, token=None):
    data = github_request(f"/repos/{repo_full_name}", token=token)
    return {
        "name": data.get("full_name", repo_full_name),
        "stars": data.get("stargazers_count", 0),
        "forks": data.get("forks_count", 0),
        "open_issues": data.get("open_issues_count", 0),
        "last_push": (data.get("pushed_at", "")[:10] if data.get("pushed_at") else ""),
    }


def _validate_search_response(data, context):
    """Reject truncated or malformed GitHub Search responses so incomplete counts are never cached."""
    if not isinstance(data, dict) or "total_count" not in data:
        raise FetchError(f"GitHub search missing total_count ({context})")
    if data.get("incomplete_results") is True:
        raise FetchError(f"GitHub search returned incomplete_results=true ({context})")
    count = data["total_count"]
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise FetchError(f"GitHub search invalid total_count={count!r} ({context})")
    return count


def fetch_topic_stats(token=None):
    data = github_request(
        "/search/repositories",
        token=token,
        params={"q": f"topic:{TOPIC_QUERY}", "per_page": 1, "sort": "stars"},
    )
    total_repos = _validate_search_response(data, "topic total_repos")
    time.sleep(2)
    top_data = github_request(
        "/search/repositories",
        token=token,
        params={"q": f"topic:{TOPIC_QUERY}", "per_page": 100, "sort": "stars", "order": "desc"},
    )
    _validate_search_response(top_data, "topic top_100")
    top_100_stars = sum(item.get("stargazers_count", 0) for item in top_data.get("items", []))
    return {"total_repos": total_repos, "top_100_stars": top_100_stars, "total_stars": top_100_stars}


def fetch_monthly_activity(token=None, stored=None, today=None, years_back=3):
    today = today or datetime.now(timezone.utc)
    stored = stored or {}
    months = generate_month_range(years_back=years_back, today=today)
    monthly = []
    reused = 0

    for year, month in months:
        month_str = f"{year:04d}-{month:02d}"
        if month_str in stored and not month_is_open(year, month, today):
            monthly.append({"date": month_str, "new_repos": stored[month_str]})
            reused += 1
            continue

        last_day = calendar.monthrange(year, month)[1]
        start_date = f"{year:04d}-{month:02d}-01"
        end_date = f"{year:04d}-{month:02d}-{last_day:02d}"
        query = f"topic:{TOPIC_QUERY} created:{start_date}..{end_date}"
        data = github_request("/search/repositories", token=token, params={"q": query, "per_page": 1})
        new_repos = _validate_search_response(data, f"monthly {month_str}")
        monthly.append({"date": month_str, "new_repos": new_repos})
        print(f"  {month_str}: {new_repos} new repos")
        time.sleep(2)

    print(f"Reused {reused} closed-month GitHub counts")
    return monthly


def fetch_live_data(token, stored, today):
    repos = []
    for repo_name in TRACKED_REPOS:
        print(f"Fetching repo: {repo_name}")
        repos.append(fetch_repo_info(repo_name, token=token))
        time.sleep(1)

    print("Fetching topic stats...")
    topic_stats = fetch_topic_stats(token=token)
    time.sleep(2)

    print("Fetching monthly activity...")
    monthly_activity = fetch_monthly_activity(token=token, stored=stored, today=today)
    return repos, topic_stats, monthly_activity


def generate_mock_data(today=None):
    random.seed(42)
    today = today or datetime.now(timezone.utc)
    repos = [
        {"name": "open-quantum-safe/liboqs", "stars": 2650, "forks": 620, "open_issues": 140, "last_push": today.strftime("%Y-%m-%d")},
        {"name": "pq-crystals/kyber", "stars": 1020, "forks": 310, "open_issues": 42, "last_push": (today - timedelta(days=5)).strftime("%Y-%m-%d")},
        {"name": "pq-crystals/dilithium", "stars": 790, "forks": 225, "open_issues": 28, "last_push": (today - timedelta(days=8)).strftime("%Y-%m-%d")},
    ]
    topic_stats = {"total_repos": 1200, "top_100_stars": 32000, "total_stars": 32000}
    months = generate_month_range(years_back=3, today=today)
    monthly = []
    for idx, (year, month) in enumerate(months):
        val = max(1, round(10 * (1 + idx * 0.03) * random.gauss(1.0, 0.2)))
        monthly.append({"date": f"{year:04d}-{month:02d}", "new_repos": val})
    return repos, topic_stats, monthly


def build_output(repos, topic_stats, monthly_activity, is_mock, today=None):
    ref = today or datetime.now(timezone.utc)
    return {
        "metadata": {
            "source": "GitHub API",
            "last_updated": ref.strftime("%Y-%m-%d"),
            "mock": is_mock,
            "cache_schema_version": CACHE_SCHEMA_VERSION,
        },
        "repos": repos,
        "topic_stats": topic_stats,
        "monthly_activity": monthly_activity,
    }


def main():
    parser = argparse.ArgumentParser(description="Track GitHub activity for PQC libraries")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--token", type=str, default=None)
    args = parser.parse_args()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(RAW_DIR, exist_ok=True)
    output_path = os.path.join(OUTPUT_DIR, "activity.json")
    today = datetime.now(timezone.utc)

    if args.mock:
        repos, topic_stats, monthly_activity = generate_mock_data(today)
    else:
        token = args.token or os.environ.get("GITHUB_TOKEN")
        stored = load_stored_monthly(output_path)
        try:
            repos, topic_stats, monthly_activity = fetch_live_data(token, stored, today)
        except FetchError as e:
            print(f"[ERROR] GitHub PQC fetch failed: {e}", file=sys.stderr)
            print("Previous activity.json left unchanged.", file=sys.stderr)
            sys.exit(1)

    output = build_output(repos, topic_stats, monthly_activity, is_mock=args.mock, today=today)
    if args.dry_run:
        print("[DRY RUN] Not writing activity.json")
        return

    if not args.mock and os.path.exists(output_path):
        try:
            with open(output_path, encoding="utf-8") as f:
                prior = json.load(f)
            if (
                prior.get("repos") == output["repos"]
                and prior.get("topic_stats") == output["topic_stats"]
                and prior.get("monthly_activity") == output["monthly_activity"]
                and not prior.get("metadata", {}).get("mock")
            ):
                print("GitHub PQC stats unchanged; leaving activity.json untouched.")
                return
        except (OSError, json.JSONDecodeError):
            pass

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    print(f"Output written to {output_path}")


if __name__ == "__main__":
    main()
