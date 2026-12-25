#!/usr/bin/env python3
"""
Signal health gate for Quantum Qanary.

Validates every automated collector and composite artifact, enforcing:
  - present & parseable JSON
  - minimum non-empty records (zero-collapse refusal)
  - has_nonzero (never silently accept all-zero collector output)
  - explicit metadata.mock is False assertion on every live collector
  - separation of last_checked (liveness) vs last_observed (newest real datum)
  - explicit recording of collector failures passed via --failed

Usage:
  python normalizers/validate.py
  python normalizers/validate.py --report-only --failed arxiv
"""

import argparse
import json
import os
import sys
from datetime import date, datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALERT_LEVELS = {"GREEN", "YELLOW", "ORANGE", "RED"}


def _load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _as_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _parse_date(value):
    """Parse YYYY-MM-DD, ISO timestamp, or YYYY-MM into a date object, or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            pass
    if len(raw) == 7 and raw[4] == "-":
        try:
            y, m = raw.split("-")
            return date(int(y), int(m), 1)
        except ValueError:
            pass
    return None


def _days_old(observed_str, ref_date):
    d = _parse_date(observed_str)
    if d is None:
        return None
    return max(0, (ref_date - d).days)


def _month_lag(ym, ref_date):
    if not isinstance(ym, str):
        return None
    try:
        y, m = ym.split("-")
        return (ref_date.year * 12 + ref_date.month) - (int(y) * 12 + int(m))
    except (ValueError, AttributeError):
        return None


def _check_arxiv(data, ref_date, now_iso, failed):
    if not isinstance(data, dict):
        return _missing_record(now_iso, failed, "paper_counts.json missing or unreadable")
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    agg = data.get("aggregate") if isinstance(data.get("aggregate"), list) else []
    mock_val = meta.get("mock")
    not_mock = mock_val is False
    n_records = len(agg)
    n_nonzero = sum(
        1 for row in agg
        if isinstance(row, dict) and (_as_number(row.get("total")) or 0) > 0
    )
    non_future = [
        row.get("date")
        for row in agg
        if isinstance(row, dict)
        and _month_lag(row.get("date"), ref_date) is not None
        and _month_lag(row.get("date"), ref_date) >= 0
    ]
    newest_ym = max(non_future) if non_future else None
    lag_mo = _month_lag(newest_ym, ref_date) if newest_ym else None
    last_observed = meta.get("last_updated") if isinstance(meta.get("last_updated"), str) else newest_ym
    # Counts stand still over arXiv weekends and holidays; the check date does not.
    checked_at = meta.get("last_checked") or meta.get("last_updated")
    checked_age = _days_old(checked_at, ref_date)
    checks = {
        "present": True,
        "min_records": n_records >= 12,
        "has_nonzero": n_nonzero > 0,
        "not_mock": not_mock,
        "fresh": lag_mo is not None and lag_mo <= 2 and checked_age is not None and checked_age <= 3,
        "collector_ok": not failed,
    }
    return _finalize("arxiv", checks, n_records, n_nonzero, mock_val, checked_at or now_iso, last_observed, lag_months=lag_mo)


def _check_github_pqc(data, ref_date, now_iso, failed):
    if not isinstance(data, dict):
        return _missing_record(now_iso, failed, "github_pqc/processed/activity.json missing or unreadable")
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    repos = data.get("repos") if isinstance(data.get("repos"), list) else []
    topic_stats = data.get("topic_stats") if isinstance(data.get("topic_stats"), dict) else {}
    mock_val = meta.get("mock")
    not_mock = mock_val is False
    n_records = len(repos)
    total_stars = sum(
        _as_number(r.get("stars")) or 0
        for r in repos if isinstance(r, dict)
    )
    topic_repos = sum(
        (_as_number(v.get("total_count")) or 0)
        for v in topic_stats.values() if isinstance(v, dict)
    )
    n_nonzero = n_records if (total_stars > 0 or topic_repos > 0) else 0
    last_observed = meta.get("last_updated") if isinstance(meta.get("last_updated"), str) else None
    age_days = _days_old(last_observed, ref_date)
    checks = {
        "present": True,
        "min_records": n_records >= 1 or topic_repos >= 1,
        "has_nonzero": total_stars > 0 or topic_repos > 0,
        "not_mock": not_mock,
        "fresh": age_days is not None and age_days <= 14,
        "collector_ok": not failed,
    }
    return _finalize("github_pqc", checks, n_records, n_nonzero, mock_val, now_iso, last_observed, age_days=age_days)


def _check_tls_pqc(data, ref_date, now_iso, failed):
    if not isinstance(data, dict):
        return _missing_record(now_iso, failed, "live_signals/tls_pqc.json missing or unreadable")
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    targets = data.get("targets") if isinstance(data.get("targets"), list) else []
    mock_val = meta.get("mock")
    not_mock = mock_val is False
    n_records = len(targets)
    n_ok = sum(1 for t in targets if isinstance(t, dict) and t.get("status") == "ok")
    last_observed = meta.get("last_updated") if isinstance(meta.get("last_updated"), str) else None
    age_days = _days_old(last_observed, ref_date)
    checks = {
        "present": True,
        "min_records": n_records >= 1,
        "has_nonzero": n_ok > 0,
        "not_mock": not_mock,
        "fresh": age_days is not None and age_days <= 90,
        "collector_ok": not failed,
    }
    return _finalize("tls_pqc", checks, n_records, n_ok, mock_val, now_iso, last_observed, age_days=age_days)


def _check_btc_pq(data, ref_date, now_iso, failed):
    if not isinstance(data, dict):
        return _missing_record(now_iso, failed, "live_signals/btc_pq.json missing or unreadable")
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    bips = data.get("bips") if isinstance(data.get("bips"), list) else []
    mock_val = meta.get("mock")
    not_mock = mock_val is False
    n_records = len(bips)
    n_nonzero = sum(1 for b in bips if isinstance(b, dict) and b.get("number"))
    last_observed = meta.get("last_updated") if isinstance(meta.get("last_updated"), str) else None
    age_days = _days_old(last_observed, ref_date)
    checks = {
        "present": True,
        "min_records": n_records >= 1,
        "has_nonzero": n_nonzero > 0,
        "not_mock": not_mock,
        "fresh": age_days is not None and age_days <= 90,
        "collector_ok": not failed,
    }
    return _finalize("btc_pq_status", checks, n_records, n_nonzero, mock_val, now_iso, last_observed, age_days=age_days)


def _check_cirg(data, ref_date, now_iso, failed):
    if not isinstance(data, dict):
        return _missing_record(now_iso, failed, "live_signals/cirg.json missing or unreadable")
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    raw_count = _as_number(data.get("statement_count"))
    count = int(raw_count) if raw_count is not None and raw_count >= 0 else 0
    mock_val = meta.get("mock")
    not_mock = mock_val is False
    last_observed = meta.get("last_updated") if isinstance(meta.get("last_updated"), str) else None
    age_days = _days_old(last_observed, ref_date)
    checks = {
        "present": True,
        "min_records": count >= 1,
        "has_nonzero": count > 0,
        "not_mock": not_mock,
        "fresh": age_days is not None and age_days <= 90,
        "collector_ok": not failed,
    }
    return _finalize("cirg_watch", checks, count, count, mock_val, now_iso, last_observed, age_days=age_days)


def _check_ecdlp_pairings(data, ref_date, now_iso, failed):
    if not isinstance(data, dict):
        return _missing_record(now_iso, failed, "live_signals/ecdlp_pairings.json missing or unreadable")
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    ladder = data.get("ladder") if isinstance(data.get("ladder"), list) else []
    raw_count = _as_number(data.get("ladder_count"))
    ladder_count = int(raw_count) if raw_count is not None and raw_count >= 0 else len(ladder)
    n_valid = sum(
        1 for c in ladder
        if isinstance(c, dict) and c.get("curve_id") and c.get("name")
    )
    mock_val = meta.get("mock")
    not_mock = mock_val is False
    checked_at = meta.get("last_checked") if isinstance(meta.get("last_checked"), str) else (
        meta.get("checked_at") if isinstance(meta.get("checked_at"), str) else None
    )
    last_observed = meta.get("last_updated") if isinstance(meta.get("last_updated"), str) else None
    checked_age = _days_old(checked_at or last_observed, ref_date)
    checks = {
        "present": True,
        "min_records": ladder_count >= 17 and len(ladder) >= 17,
        "has_nonzero": n_valid >= 17,
        "not_mock": not_mock,
        "fresh": checked_age is not None and checked_age <= 90,
        "collector_ok": not failed,
    }
    return _finalize("ecdlp_pairings", checks, len(ladder), n_valid, mock_val, checked_at or now_iso, last_observed, age_days=checked_age)


def _check_alerts(data, ref_date, now_iso, failed):
    if not isinstance(data, dict):
        return _missing_record(now_iso, failed, "alerts/status.json missing or unreadable")
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    tracks = data.get("tracks") if isinstance(data.get("tracks"), dict) else {}
    level = data.get("current_level")
    checked_at = meta.get("last_checked") if isinstance(meta.get("last_checked"), str) else None
    last_observed = meta.get("last_updated") if isinstance(meta.get("last_updated"), str) else None
    checked_age = _days_old(checked_at, ref_date)
    checks = {
        "present": True,
        "min_records": len(tracks) >= 3,
        "has_nonzero": level in ALERT_LEVELS,
        "not_mock": True,
        "fresh": checked_age is not None and checked_age <= 3,
        "collector_ok": not failed,
    }
    return _finalize(
        "alerts",
        checks,
        len(tracks),
        1 if level in ALERT_LEVELS else 0,
        False,
        checked_at or now_iso,
        last_observed,
        age_days=checked_age,
    )


def _check_qday(data, ref_date, now_iso, failed):
    if not isinstance(data, dict):
        return _missing_record(now_iso, failed, "composite/qday_distance.json missing or unreadable")
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    est = data.get("estimate") if isinstance(data.get("estimate"), dict) else {}
    mid = _as_number(est.get("midpoint_years"))
    last_observed = meta.get("last_updated") if isinstance(meta.get("last_updated"), str) else None
    age_days = _days_old(last_observed, ref_date)
    has_val = mid is not None and mid > 0
    checks = {
        "present": True,
        "min_records": has_val,
        "has_nonzero": has_val,
        "not_mock": True,
        "fresh": age_days is not None and age_days <= 14,
        "collector_ok": not failed,
    }
    return _finalize("qday_distance", checks, 1 if has_val else 0, 1 if has_val else 0, False, now_iso, last_observed, age_days=age_days)


def _missing_record(now_iso, failed, reason):
    return {
        "ok": False,
        "mock": None,
        "last_checked": now_iso,
        "last_observed": None,
        "n_records": 0,
        "n_nonzero": 0,
        "checks": {
            "present": False,
            "min_records": False,
            "has_nonzero": False,
            "not_mock": False,
            "fresh": False,
            "collector_ok": not failed,
        },
        "reason": reason,
    }


def _finalize(name, checks, n_records, n_nonzero, mock_val, last_checked, last_observed, age_days=None, lag_months=None):
    ok = all(checks.values())
    reasons = []
    if not checks.get("collector_ok", True):
        reasons.append("collector exited non-zero during run")
    if not checks.get("not_mock", True):
        reasons.append(f"metadata.mock must be explicit false (got {mock_val!r})")
    if not checks.get("min_records", True):
        reasons.append(f"insufficient records ({n_records})")
    if not checks.get("has_nonzero", True):
        reasons.append("zero-collapse detected (all values zero/empty)")
    if not checks.get("fresh", True):
        reasons.append(f"stale observation ({last_observed})")

    rec = {
        "ok": ok,
        "mock": mock_val,
        "last_checked": last_checked,
        "last_observed": last_observed,
        "n_records": n_records,
        "n_nonzero": n_nonzero,
        "checks": checks,
        "reason": "; ".join(reasons) if reasons else "healthy",
    }
    if age_days is not None:
        rec["age_days"] = age_days
    if lag_months is not None:
        rec["lag_months"] = lag_months
    return rec


SIGNAL_SPECS = [
    ("arxiv", "data/arxiv/processed/paper_counts.json", _check_arxiv),
    ("github_pqc", "data/github_pqc/processed/activity.json", _check_github_pqc),
    ("tls_pqc", "data/live_signals/tls_pqc.json", _check_tls_pqc),
    ("btc_pq_status", "data/live_signals/btc_pq.json", _check_btc_pq),
    ("cirg_watch", "data/live_signals/cirg.json", _check_cirg),
    ("ecdlp_pairings", "data/live_signals/ecdlp_pairings.json", _check_ecdlp_pairings),
    ("alerts", "data/alerts/status.json", _check_alerts),
    ("qday_distance", "data/composite/qday_distance.json", _check_qday),
]


def validate(base_dir=None, as_of=None, failed_collectors=None):
    """Validate all Quantum Qanary signals and return a structured signal_health dict."""
    root = base_dir or BASE_DIR
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    ref_date = now.date()
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    failed_set = {s.strip() for s in (failed_collectors or []) if s and s.strip()}

    signals = {}
    observed_dates = []
    for key, rel_path, fn in SIGNAL_SPECS:
        data = _load_json(os.path.join(root, rel_path))
        rec = fn(data, ref_date, now_iso, key in failed_set)
        signals[key] = rec
        d = _parse_date(rec.get("last_observed"))
        if d is not None:
            observed_dates.append(d)

    scored_failures = [k for k, r in signals.items() if not r["ok"]]
    ok = len(scored_failures) == 0 and len(failed_set) == 0

    return {
        "schema_version": "1.0",
        "canary": "quantum",
        "as_of": ref_date.isoformat(),
        "last_checked": now_iso,
        "last_observed": max(observed_dates).isoformat() if observed_dates else None,
        "ok": ok,
        "gate": "pass" if ok else "FAIL",
        "collector_failures": sorted(failed_set),
        "scored_failures": scored_failures,
        "signals": signals,
    }


def save_health(health, base_dir=None):
    root = base_dir or BASE_DIR
    out_path = os.path.join(root, "data", "composite", "signal_health.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(health, f, indent=2)
    return out_path


def print_report(health):
    print(f"Quantum Qanary signal health — as of {health['as_of']} (checked {health['last_checked']})\n")
    for key, r in health["signals"].items():
        mark = "ok" if r["ok"] else "FAIL"
        print(f"  {key:15s} {mark:4s}  n={r['n_records']:>4d}  obs={str(r['last_observed']):10s}  {r['reason']}")
    print(f"\n  GATE: {'PASS' if health['ok'] else 'FAIL'}")


def main():
    parser = argparse.ArgumentParser(description="Quantum Qanary signal health gate")
    parser.add_argument("--report-only", action="store_true", help="Write signal_health.json and exit 0")
    parser.add_argument("--failed", default="", help="Comma-separated list of collectors that exited non-zero")
    args = parser.parse_args()

    failed = [s.strip() for s in args.failed.split(",") if s.strip()]
    health = validate(failed_collectors=failed)
    print_report(health)
    path = save_health(health)
    print(f"  Wrote {os.path.relpath(path, BASE_DIR)}")

    if not health["ok"] and not args.report_only:
        sys.exit(1)


if __name__ == "__main__":
    main()
