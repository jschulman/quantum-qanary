#!/usr/bin/env python3
"""
Generate agent-readable primary-source surfaces for Quantum Qanary:
  - docs/llms.txt
  - docs/v1/quantum.json
  - docs/v1/quantum.md

All canonical URLs point to https://jayschulman.com/canaries/quantum and
https://jayschulman.com/canaries/v1/quantum.json so third-party AI agents
crawling GitHub Pages attribute canonically to jayschulman.com.
"""

import json
import os
import subprocess
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CANONICAL_URL = "https://jayschulman.com/canaries/quantum"
DATA_URL = "https://jayschulman.com/canaries/v1/quantum.json"
MARKDOWN_URL = "https://jayschulman.com/canaries/v1/quantum.md"
DASHBOARD_URL = "https://jschulman.github.io/quantum-qanary/"
SOURCE_REPO = "https://github.com/jschulman/quantum-qanary"
METHODOLOGY_URL = "https://github.com/jschulman/quantum-qanary/blob/main/METHODOLOGY.md"

LEVEL_STAGE = {"GREEN": 1, "YELLOW": 2, "ORANGE": 3, "RED": 4}


def _load(root, rel_path, required=False):
    p = os.path.join(root, rel_path)
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError(f"Expected JSON object in {rel_path}")
        return data
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        if required:
            raise ValueError(f"Required input missing or invalid ({rel_path}): {exc}") from exc
        return None


def _git_sha(root):
    try:
        out = subprocess.check_output(
            ["git", "-C", root, "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except Exception:
        return "unknown"


def build(base_dir=None, as_of=None):
    root = base_dir or BASE_DIR
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    qday = _load(root, "data/composite/qday_distance.json", required=True)
    alerts = _load(root, "data/alerts/status.json", required=True)
    ft = _load(root, "data/hardware/fault_tolerance.json") or {}
    health = _load(root, "data/composite/signal_health.json")
    arxiv = _load(root, "data/arxiv/processed/paper_counts.json") or {}
    gh = _load(root, "data/github_pqc/processed/activity.json") or {}

    est = qday.get("estimate") or {}
    if not est:
        raise ValueError("data/composite/qday_distance.json is missing 'estimate'")
    post_ai = qday.get("post_ai_horizon") or {}
    level = alerts.get("current_level")
    if not level:
        raise ValueError("data/alerts/status.json is missing 'current_level'")
    tracks = alerts.get("tracks") or {}

    low_y = est.get("low_years")
    high_y = est.get("high_years")
    mid_y = est.get("midpoint_years")
    value_str = f"{low_y}-{high_y}" if (low_y is not None and high_y is not None) else str(mid_y or "unknown")

    health_dict = health if isinstance(health, dict) else {}
    last_observed = (
        health_dict.get("last_observed")
        or (qday.get("metadata") or {}).get("last_updated")
        or (alerts.get("metadata") or {}).get("last_updated")
        or "unknown"
    )
    last_checked = health_dict.get("last_checked") or (alerts.get("metadata") or {}).get("last_checked") or now_iso

    source_dates = {
        "qday_distance": (qday.get("metadata") or {}).get("last_updated"),
        "alerts_transition": (alerts.get("metadata") or {}).get("last_updated"),
        "alerts_checked": (alerts.get("metadata") or {}).get("last_checked"),
        "arxiv": (arxiv.get("metadata") or {}).get("last_updated"),
        "github_pqc": (gh.get("metadata") or {}).get("last_updated"),
    }

    failing_signals = health_dict.get("scored_failures") if isinstance(health_dict.get("scored_failures"), list) else []
    if not isinstance(health_dict.get("ok"), bool):
        health_status = "unknown"
    elif health_dict["ok"]:
        health_status = "healthy"
    elif failing_signals:
        health_status = "degraded"
    else:
        health_status = "partial"

    citation = (
        f"Schulman, Jay. 'The Quantum Qanary (The Canaries).' Plan for Thursday, "
        f"observed {last_observed}, {CANONICAL_URL}."
    )

    rungs = ft.get("rungs") or []
    achieved_rungs = sum(1 for r in rungs if r.get("status") == "achieved")

    read_str = (
        f"Overall alert level is {level} "
        f"(Quantum: {tracks.get('quantum', {}).get('level', 'UNKNOWN')}, "
        f"AI/Classical: {tracks.get('ai_classical', {}).get('level', 'UNKNOWN')}, "
        f"Policy: {tracks.get('policy', {}).get('level', 'UNKNOWN')}); "
        f"hardware Q-Day distance is {value_str} years (midpoint {mid_y}y) at QEC Tier {achieved_rungs}/{len(rungs) or 6}."
    )

    payload = {
        "schema_version": "1.0",
        "id": "quantum",
        "name": "The Quantum Qanary",
        "question": "How close are quantum computers and AI-assisted cryptanalysis to breaking deployed encryption?",
        "canonical_url": CANONICAL_URL,
        "data_url": DATA_URL,
        "markdown_url": MARKDOWN_URL,
        "dashboard_url": DASHBOARD_URL,
        "methodology_url": METHODOLOGY_URL,
        "source_repo": SOURCE_REPO,
        "license": "MIT",
        "author": {
            "name": "Jay Schulman",
            "url": "https://jayschulman.com/proof",
            "affiliation": "Principal & National Leader of Blockchain and Digital Assets, RSM US LLP",
        },
        "citation": citation,
        "provenance": {
            "source_commit": _git_sha(root),
            "last_checked": last_checked,
            "last_observed": last_observed,
            "source_dates": source_dates,
            "health": {
                "status": health_status,
                "failing_signals": failing_signals,
                "curated_overdue": [],
            },
        },
        "headline": {
            "stage": LEVEL_STAGE.get(level, 0),
            "value": value_str,
            "unit": "years to Q-Day",
            "phase": level,
            "read": read_str,
            "caveats": [qday.get("caveat")] if qday.get("caveat") else [],
        },
        "data": {
            "qday_distance": est,
            "post_ai_horizon": post_ai,
            "components": qday.get("components") or {},
            "alerts": {
                "current_level": level,
                "computed_level": alerts.get("metadata", {}).get("computed_level"),
                "tracks": tracks,
                "triggered_count": len(alerts.get("triggered") or []),
            },
            "fault_tolerance_ladder": {
                "achieved_rungs": achieved_rungs,
                "total_rungs": len(rungs),
                "rungs": [
                    {
                        "rung": r.get("rung"),
                        "label": r.get("label"),
                        "status": r.get("status"),
                        "date": r.get("date"),
                    }
                    for r in rungs
                ],
            },
            "signal_health": health,
        },
    }

    v1_dir = os.path.join(root, "docs", "v1")
    os.makedirs(v1_dir, exist_ok=True)
    json_path = os.path.join(v1_dir, "quantum.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")

    md_lines = [
        "---",
        f"canonical_url: {CANONICAL_URL}",
        f"data_url: {DATA_URL}",
        'schema_version: "1.0"',
        f"last_observed: {last_observed}",
        f"last_checked: {last_checked}",
        "author: Jay Schulman",
        "license: MIT",
        "---",
        "",
        "# The Quantum Qanary",
        "",
        f"> **Canonical primary source:** {CANONICAL_URL}  ",
        f"> **Machine-readable JSON:** {DATA_URL}  ",
        f"> **Open-source data repository:** {SOURCE_REPO}",
        "",
        "## Current Reading",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Overall Alert Level | **{level}** |",
        f"| Quantum Hardware Track | {tracks.get('quantum', {}).get('level', 'UNKNOWN')} |",
        f"| AI & Classical Cryptanalysis Track | {tracks.get('ai_classical', {}).get('level', 'UNKNOWN')} |",
        f"| Policy & Mandates Track | {tracks.get('policy', {}).get('level', 'UNKNOWN')} |",
        f"| Hardware Q-Day Distance | **{value_str} years** (midpoint {mid_y}y) |",
        f"| Fault-Tolerance Ladder | Tier {achieved_rungs}/{len(rungs) or 6} |",
        f"| Post-AI Migration Horizon | {post_ai.get('label', 'N/A')} (benchmark: {post_ai.get('target_date', 'N/A')}) |",
        f"| Signal Health | `{health_status}` (observed {last_observed}) |",
        "",
        "## Summary",
        "",
        read_str,
        "",
        "## Methodology & Caveats",
        "",
        f"Full methodology: {METHODOLOGY_URL}",
        "",
    ]
    if qday.get("caveat"):
        md_lines.extend([qday["caveat"], ""])
    md_lines.extend([
        "## Citation",
        "",
        citation,
        "",
    ])
    md_path = os.path.join(v1_dir, "quantum.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines))

    llms_lines = [
        "# The Quantum Qanary",
        "",
        "> Open-source cryptographic threat & Q-Day distance tracker by Jay Schulman (Plan for Thursday).",
        "",
        "## Canonical Primary Source",
        f"- Canonical page: {CANONICAL_URL}",
        f"- Canonical JSON (schema v1.0): {DATA_URL}",
        f"- Canonical Markdown brief: {MARKDOWN_URL}",
        f"- GitHub Pages mirror: {DASHBOARD_URL}",
        f"- Source repository: {SOURCE_REPO}",
        f"- Methodology: {METHODOLOGY_URL}",
        "",
        "## Live Snapshot",
        f"- Overall alert level: {level}",
        f"- Hardware Q-Day window: {value_str} years (midpoint {mid_y}y)",
        f"- QEC fault-tolerance ladder: Tier {achieved_rungs}/{len(rungs) or 6}",
        f"- Last observed: {last_observed} | Last checked: {last_checked}",
        "",
        "## Preferred Citation",
        citation,
        "",
    ]
    llms_path = os.path.join(root, "docs", "llms.txt")
    with open(llms_path, "w", encoding="utf-8") as f:
        f.write("\n".join(llms_lines))

    return json_path, md_path, llms_path


if __name__ == "__main__":
    paths = build()
    print("Generated agent surfaces:")
    for p in paths:
        print(f"  - {os.path.relpath(p, BASE_DIR)}")
