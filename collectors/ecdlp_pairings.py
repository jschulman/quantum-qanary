#!/usr/bin/env python3
"""
Quantum Qanary - ecdlp.live Pairing-Friendly Curve Ladder Collector

Tracks the 17-curve pairing-friendly main ladder (SS-36 through BLS24-509)
indexed at https://ecdlp.live/llms.txt and filters https://ecdlp.live/feed.xml
to all-time records, >=64-bit calibrated security breaks, and canary alerts on
that ladder. Routine daily solves on small prime or sub-64-bit rungs are
excluded so signal stays clear.

Preserves prior output on fetch or parse failure and exits non-zero; never
writes an empty ladder or zero-break snapshot when a source read fails.

Usage:
  python collectors/ecdlp_pairings.py
  python collectors/ecdlp_pairings.py --mock
  python collectors/ecdlp_pairings.py --dry-run
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_PATH = os.path.join(BASE_DIR, "data", "live_signals", "ecdlp_pairings.json")

LLMS_URL = "https://ecdlp.live/llms.txt"
FEED_URL = "https://ecdlp.live/feed.xml"
USER_AGENT = "QuantumQanary/2.0"

EXPECTED_MIN_LADDER_CURVES = 17
MIN_SECURITY_BITS = 64

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def fetch_text(url, timeout=20):
    """Fetch UTF-8 text from url using a generic non-identifying User-Agent."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_pairing_ladder(llms_text):
    """Parse the 17-curve pairing-friendly main ladder from ecdlp.live/llms.txt.

    Excludes Auxiliary curves and Prime-track curves. Raises RuntimeError if the
    Pairing-Friendly Track section is missing or incomplete.
    """
    if not isinstance(llms_text, str) or not llms_text.strip():
        raise RuntimeError("ecdlp.live llms.txt response was empty")

    section_match = re.search(
        r"^##\s+Pairing-Friendly Track[^\n]*\n(.*?)(?:^##\s+|\Z)",
        llms_text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if not section_match:
        raise RuntimeError("ecdlp.live llms.txt missing '## Pairing-Friendly Track' section")

    section = section_match.group(1)
    bullet_re = re.compile(
        r"^\s*-\s+\[([^\]]+)\]\((https://ecdlp\.live/curve/([a-z0-9-]+))\)\s*:\s*(.+?)\s*$",
        flags=re.IGNORECASE,
    )

    ladder = []
    seen_ids = set()
    for line in section.splitlines():
        m = bullet_re.match(line)
        if not m:
            continue
        name = m.group(1).strip()
        url = m.group(2).strip()
        curve_id = m.group(3).strip().lower()
        rest = m.group(4).strip()

        if rest.lower().startswith("auxiliary"):
            continue
        if curve_id in seen_ids:
            continue
        seen_ids.add(curve_id)

        r_m = re.search(r"\b(\d+)b\s+r\b", rest)
        field_m = re.search(r"\b(\d+)b\s+(GF\([^)]+\))", rest)
        sec_m = re.search(r"~?2\^(\d+)\b", rest)
        k_m = re.search(r"\bk=(\d+)\b", rest)
        if not k_m and field_m:
            k_m = re.search(r"\^(\d+)", field_m.group(2))

        desc = rest
        if ";" in rest:
            desc = rest.split(";", 1)[1].strip()
            if desc.endswith(")."):
                desc = desc[:-2].strip()
            elif desc.endswith(")"):
                desc = desc[:-1].strip()
            elif desc.endswith("."):
                desc = desc[:-1].strip()

        ladder.append({
            "curve_id": curve_id,
            "name": name,
            "url": url,
            "embedding_degree": int(k_m.group(1)) if k_m else None,
            "r_bits": int(r_m.group(1)) if r_m else None,
            "target_field_bits": int(field_m.group(1)) if field_m else None,
            "target_field": field_m.group(2) if field_m else None,
            "security_bits": int(sec_m.group(1)) if sec_m else None,
            "production_canary": "production pairing canary" in rest.lower(),
            "description": desc,
        })

    if len(ladder) < EXPECTED_MIN_LADDER_CURVES:
        raise RuntimeError(
            f"ecdlp.live pairing ladder incomplete: found {len(ladder)} curves "
            f"(expected >= {EXPECTED_MIN_LADDER_CURVES})"
        )

    curve_ids = {c["curve_id"] for c in ladder}
    for required_curve in ("ss-36", "bn-128", "bn254", "bls12-381", "bls24-509"):
        if required_curve not in curve_ids:
            raise RuntimeError(
                f"ecdlp.live pairing ladder missing expected anchor curve '{required_curve}'"
            )

    return ladder


def _extract_summary_fields(summary, entry_id):
    """Extract structured metadata fields from an ecdlp.live Atom summary string."""
    proof_id = None
    m_pid = re.search(r"proof-(\d+)\b", entry_id or "") or re.search(r"proof\s+#(\d+)\b", summary or "", re.IGNORECASE)
    if m_pid:
        proof_id = int(m_pid.group(1))

    drand_round = None
    m_drand = re.search(r"drand round #(\d+)", summary or "", re.IGNORECASE)
    if m_drand:
        drand_round = int(m_drand.group(1))

    handle = None
    m_handle = re.search(r"Handle:\s*([^\.\n]+?)(?:\.\s|$)", summary or "")
    if m_handle:
        handle = m_handle.group(1).strip()

    elapsed = None
    m_elapsed = re.search(
        r"Elapsed since 00:00 UTC drop:\s*(.+?)\.\s+(?:Self-reported|Solver|Offline)",
        summary or "",
    )
    if m_elapsed:
        elapsed = m_elapsed.group(1).strip()

    compute = None
    m_compute = re.search(
        r"Self-reported compute:\s*(.+?)\.\s+(?:Solver|Offline)",
        summary or "",
    )
    if m_compute:
        compute = m_compute.group(1).strip()

    solver = None
    m_solver = re.search(r"Solver:\s*(.+?)\.\s+Offline JSON bundle:", summary or "")
    if m_solver:
        solver = m_solver.group(1).strip()

    bundle_url = None
    m_bundle = re.search(r"Offline JSON bundle:\s*(https://\S+)", summary or "")
    if m_bundle:
        bundle_url = m_bundle.group(1).rstrip(".")
    elif proof_id is not None:
        bundle_url = f"https://ecdlp.live/api/proof/{proof_id}/bundle"

    return {
        "proof_id": proof_id,
        "drand_round": drand_round,
        "handle": handle,
        "elapsed": elapsed,
        "self_reported_compute": compute,
        "solver": solver,
        "bundle_url": bundle_url,
    }


def parse_feed_events(feed_xml, ladder_by_id):
    """Parse ecdlp.live Atom feed and filter to pairing-ladder records, >=64-bit breaks, and canary alerts."""
    if not isinstance(feed_xml, str) or not feed_xml.strip():
        raise RuntimeError("ecdlp.live feed.xml response was empty")

    try:
        root = ET.fromstring(feed_xml)
    except ET.ParseError as exc:
        raise RuntimeError(f"ecdlp.live feed.xml parse error: {exc}") from exc

    if not root.tag.endswith("feed"):
        raise RuntimeError(f"Unexpected feed.xml root element: {root.tag}")

    entries = root.findall("atom:entry", ATOM_NS)
    if not entries:
        entries = root.findall("entry")
    if not entries:
        raise RuntimeError("ecdlp.live feed.xml contained 0 entries; refusing to assume zero breaks")

    events = []
    for idx, entry in enumerate(entries, start=1):
        entry_id = (entry.findtext("atom:id", "", ATOM_NS) or entry.findtext("id", "") or "").strip()
        title = (entry.findtext("atom:title", "", ATOM_NS) or entry.findtext("title", "") or "").strip()
        published = (
            entry.findtext("atom:published", "", ATOM_NS)
            or entry.findtext("atom:updated", "", ATOM_NS)
            or entry.findtext("published", "")
            or entry.findtext("updated", "")
            or ""
        ).strip()
        summary = (entry.findtext("atom:summary", "", ATOM_NS) or entry.findtext("summary", "") or "").strip()

        link_el = entry.find("atom:link", ATOM_NS)
        if link_el is None:
            link_el = entry.find("link")
        proof_url = link_el.attrib.get("href", "").strip() if link_el is not None else None

        author_el = entry.find("atom:author/atom:name", ATOM_NS)
        if author_el is None:
            author_el = entry.find("author/name")
        author = author_el.text.strip() if (author_el is not None and author_el.text) else None

        cat_el = entry.find("atom:category", ATOM_NS)
        if cat_el is None:
            cat_el = entry.find("category")
        curve_id = cat_el.attrib.get("term", "").strip().lower() if cat_el is not None else ""

        missing = []
        if not entry_id:
            missing.append("id")
        if not title:
            missing.append("title")
        if not published:
            missing.append("published/updated")
        if not curve_id:
            missing.append("category[@term]")
        if missing:
            raise RuntimeError(
                f"Malformed ecdlp.live feed.xml entry #{idx}: missing required field(s): {', '.join(missing)}"
            )

        curve = ladder_by_id.get(curve_id)
        if curve is None:
            continue

        is_record = bool(re.search(r"\[Record\]", title, flags=re.IGNORECASE))
        is_canary = bool(re.search(r"\[Canary(?:\s+Alert)?\]", title, flags=re.IGNORECASE)) or bool(
            curve.get("production_canary")
        )
        is_ge_64bit = (curve.get("security_bits") or 0) >= MIN_SECURITY_BITS

        if not (is_record or is_canary or is_ge_64bit):
            continue

        event_types = []
        if is_canary:
            event_types.append("canary")
        if is_record:
            event_types.append("record")
        if is_ge_64bit:
            event_types.append("ge_64bit")

        fields = _extract_summary_fields(summary, entry_id)
        events.append({
            "entry_id": entry_id,
            "proof_id": fields["proof_id"],
            "date": published[:10] if len(published) >= 10 else None,
            "published_at": published or None,
            "curve_id": curve["curve_id"],
            "curve_name": curve["name"],
            "embedding_degree": curve["embedding_degree"],
            "r_bits": curve["r_bits"],
            "target_field_bits": curve["target_field_bits"],
            "target_field": curve["target_field"],
            "security_bits": curve["security_bits"],
            "production_canary": curve["production_canary"],
            "event_types": event_types,
            "handle": author or fields["handle"],
            "drand_round": fields["drand_round"],
            "elapsed": fields["elapsed"],
            "self_reported_compute": fields["self_reported_compute"],
            "solver": fields["solver"],
            "title": title,
            "summary": summary,
            "proof_url": proof_url,
            "bundle_url": fields["bundle_url"],
            "curve_url": curve["url"],
            "feed_url": FEED_URL,
        })

    return events


def merge_events(new_events, prior_events):
    """Merge newly parsed events with prior recorded events, deduplicated and newest-first."""
    by_key = {}
    for ev in prior_events or []:
        if not isinstance(ev, dict):
            continue
        key = ev.get("entry_id") or (f"proof-{ev.get('proof_id')}" if ev.get("proof_id") is not None else None)
        if key:
            by_key[key] = ev
    for ev in new_events or []:
        if not isinstance(ev, dict):
            raise RuntimeError("Malformed new ecdlp_pairings event: expected dict")
        key = ev.get("entry_id") or (f"proof-{ev.get('proof_id')}" if ev.get("proof_id") is not None else None)
        if not key:
            raise RuntimeError("Malformed new ecdlp_pairings event: missing both entry_id and proof_id")
        by_key[key] = ev

    return sorted(
        by_key.values(),
        key=lambda e: (str(e.get("published_at") or e.get("date") or ""), int(e.get("proof_id") or 0)),
        reverse=True,
    )


def collect_live(now=None, prior_events=None, llms_url=LLMS_URL, feed_url=FEED_URL):
    """Fetch live ecdlp.live pairing ladder and Atom feed, returning structured signal data."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    llms_text = fetch_text(llms_url)
    ladder = parse_pairing_ladder(llms_text)
    ladder_by_id = {c["curve_id"]: c for c in ladder}

    feed_xml = fetch_text(feed_url)
    fresh_events = parse_feed_events(feed_xml, ladder_by_id)
    merged = merge_events(fresh_events, prior_events)

    return {
        "metadata": {
            "source": f"{llms_url} + {feed_url}",
            "llms_url": llms_url,
            "feed_url": feed_url,
            "last_updated": now.strftime("%Y-%m-%d"),
            "checked_at": now_iso,
            "last_checked": now_iso,
            "mock": False,
        },
        "scope": {
            "track": "pairing-friendly main ladder",
            "curve_range": f"{ladder[0]['name']} through {ladder[-1]['name']}",
            "filters": ["all-time records ([Record])", f">={MIN_SECURITY_BITS}-bit calibrated security breaks", "canary alerts"],
            "triggers_alert_level": False,
        },
        "ladder_count": len(ladder),
        "production_use_line_curves": [c["name"] for c in ladder if c["production_canary"]],
        "ladder": ladder,
        "event_count": len(merged),
        "latest": merged[0] if merged else None,
        "events": merged,
    }


def generate_mock(now):
    """Return a deterministic offline mock payload matching the live schema."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    mock_curves = [
        ("ss-36", "SS-36", 2, 36, 76, "GF(p^2)", 18, False),
        ("ss-52", "SS-52", 2, 52, 108, "GF(p^2)", 26, False),
        ("ss-128", "SS-128", 2, 126, 256, "GF(p^2)", 34, False),
        ("ss-192", "SS-192", 2, 190, 384, "GF(p^2)", 42, False),
        ("bn-96", "BN-96", 12, 96, 1141, "GF(p^12)", 47, False),
        ("mnt4-126", "MNT4-126", 4, 126, 503, "GF(p^4)", 52, False),
        ("mnt6-124", "MNT6-124", 6, 124, 744, "GF(p^6)", 54, False),
        ("cp3-240", "CP3-240", 3, 118, 720, "GF(p^3)", 57, False),
        ("mnt6-159", "MNT6-159", 6, 158, 954, "GF(p^6)", 58, False),
        ("bls12-184", "BLS12-184", 12, 124, 2208, "GF(p^12)", 61, False),
        ("bn-128", "BN-128", 12, 128, 1536, "GF(p^12)", 64, False),
        ("mnt4-298", "MNT4-298", 4, 298, 1192, "GF(p^4)", 75, False),
        ("bls12-256", "BLS12-256", 12, 172, 3070, "GF(p^12)", 85, False),
        ("rfc6509", "RFC 6509", 2, 1022, 2048, "GF(p^2)", 97, True),
        ("bn254", "BN254", 12, 254, 3044, "GF(p^12)", 100, True),
        ("bls12-381", "BLS12-381", 12, 255, 4569, "GF(p^12)", 124, True),
        ("bls24-509", "BLS24-509", 24, 409, 12205, "GF(p^24)", 185, True),
    ]
    ladder = [
        {
            "curve_id": cid,
            "name": name,
            "url": f"https://ecdlp.live/curve/{cid}",
            "embedding_degree": k,
            "r_bits": rb,
            "target_field_bits": fb,
            "target_field": tf,
            "security_bits": sb,
            "production_canary": pc,
            "description": f"{name} pairing curve (mock)",
        }
        for cid, name, k, rb, fb, tf, sb, pc in mock_curves
    ]
    ev = {
        "entry_id": "tag:ecdlp.live,2026-12-22:proof-3829",
        "proof_id": 3829,
        "date": "2026-12-22",
        "published_at": "2026-12-22T10:44:02.584Z",
        "curve_id": "bn-128",
        "curve_name": "BN-128",
        "embedding_degree": 12,
        "r_bits": 128,
        "target_field_bits": 1536,
        "target_field": "GF(p^12)",
        "security_bits": 64,
        "production_canary": False,
        "event_types": ["record", "ge_64bit"],
        "handle": "hellkama_eu",
        "drand_round": 35031412,
        "elapsed": "10h 44m 02s",
        "self_reported_compute": "10h 02m 43s",
        "solver": "Sauna is all you need - writeup: https://hellkama.eu/BN-128",
        "title": "[Record] BN-128 broken by hellkama_eu in 10h 44m 02s (self-reported compute 10h 02m 43s)",
        "summary": "Verified proof #3829 on BN-128 (2026-12-22 UTC, drand round #35031412).",
        "proof_url": "https://ecdlp.live/proof/3829",
        "bundle_url": "https://ecdlp.live/api/proof/3829/bundle",
        "curve_url": "https://ecdlp.live/curve/bn-128",
        "feed_url": FEED_URL,
    }
    return {
        "metadata": {
            "source": "https://ecdlp.live/ (mock)",
            "llms_url": LLMS_URL,
            "feed_url": FEED_URL,
            "last_updated": now.strftime("%Y-%m-%d"),
            "checked_at": now_iso,
            "last_checked": now_iso,
            "mock": True,
        },
        "scope": {
            "track": "pairing-friendly main ladder",
            "curve_range": "SS-36 through BLS24-509",
            "filters": ["all-time records ([Record])", f">={MIN_SECURITY_BITS}-bit calibrated security breaks", "canary alerts"],
            "triggers_alert_level": False,
        },
        "ladder_count": len(ladder),
        "production_use_line_curves": [c["name"] for c in ladder if c["production_canary"]],
        "ladder": ladder,
        "event_count": 1,
        "latest": ev,
        "events": [ev],
    }


def main():
    parser = argparse.ArgumentParser(description="Collect ecdlp.live pairing-friendly curve ladder records and >=64-bit breaks")
    parser.add_argument("--mock", action="store_true", help="Write deterministic mock data")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and parse without writing output file")
    parser.add_argument("--llms-url", default=LLMS_URL, help=argparse.SUPPRESS)
    parser.add_argument("--feed-url", default=FEED_URL, help=argparse.SUPPRESS)
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    prior_events = []
    if not args.mock and os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as f:
                prior_doc = json.load(f)
            if not prior_doc.get("metadata", {}).get("mock"):
                prior_events = prior_doc.get("events", [])
        except (OSError, ValueError, json.JSONDecodeError):
            prior_events = []

    try:
        data = (
            generate_mock(now)
            if args.mock
            else collect_live(now=now, prior_events=prior_events, llms_url=args.llms_url, feed_url=args.feed_url)
        )
    except Exception as exc:
        print(f"[ERROR] ecdlp_pairings fetch failed: {exc}", file=sys.stderr)
        print("Previous ecdlp_pairings.json left unchanged.", file=sys.stderr)
        sys.exit(1)

    print(f"  ecdlp.live pairing-friendly ladder curves: {data['ladder_count']}")
    print(f"  Qualifying pairing events (records / >=64-bit / canary): {data['event_count']}")
    if data["latest"]:
        lat = data["latest"]
        print(
            f"  Latest: {lat['curve_name']} proof #{lat.get('proof_id')} by {lat.get('handle')} "
            f"({', '.join(lat.get('event_types', []))}) on {lat.get('date')}"
        )

    if args.dry_run:
        return

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    if not args.mock and os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as f:
                prior = json.load(f)
            prior_meta = prior.get("metadata", {}) if isinstance(prior.get("metadata"), dict) else {}
            unchanged = (
                prior.get("ladder") == data["ladder"]
                and prior.get("events") == data["events"]
                and not prior_meta.get("mock")
            )
            if unchanged:
                prior_checked_day = str(prior_meta.get("last_checked") or prior_meta.get("checked_at") or "")[:10]
                new_checked_day = str(data["metadata"].get("last_checked") or "")[:10]
                if prior_checked_day == new_checked_day:
                    print("ecdlp.live pairing ladder and events unchanged since today's check; skipping write.")
                    return
                # Refresh last_checked/checked_at once per UTC day while preserving last_updated.
                if prior_meta.get("last_updated"):
                    data["metadata"]["last_updated"] = prior_meta["last_updated"]
        except (OSError, json.JSONDecodeError):
            pass

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    print(f"Wrote {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
