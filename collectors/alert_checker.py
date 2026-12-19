#!/usr/bin/env python3
"""
Quantum Qanary - Multi-Track Alert Level Checker (v2)

Reads all structured signal files and computes independent alert levels across
three tracks:
  1. quantum      — RSA/ECDLP ladders, logical qubits (>=100 ORANGE), fault tolerance
  2. ai_classical — AI & classical cryptanalysis entries in data/factoring/records.json
  3. policy       — Enforceable government PQC mandates & cyber insurance requirements

Overall computed_level = max(quantum, ai_classical, policy).
Eliminates the v1 sticky one-way latch: computed_triggers are regenerated from
scratch on every run from underlying source files (never fed back into themselves),
while historical baseline_events stay explicitly separated.

Usage:
  python collectors/alert_checker.py
  python collectors/alert_checker.py --dry-run
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ALERT_LEVELS = ["GREEN", "YELLOW", "ORANGE", "RED"]

# Canonical logical-qubit ORANGE threshold (matches METHODOLOGY.md & DOE Genesis Q Tier 1)
LOGICAL_QUBIT_ORANGE_THRESHOLD = 100

# Evidentiary tiers permitted to trigger automated ORANGE/RED on the AI/Classical track
HIGH_CONFIDENCE_AI_TIERS = {"official_advisory", "review_group", "confirmed_break"}


def load_json(relative_path, base_dir=None):
    """Load a JSON file relative to the project base directory."""
    root = base_dir or BASE_DIR
    full_path = os.path.join(root, relative_path)
    try:
        with open(full_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"  [WARN] File not found: {full_path}", file=sys.stderr)
        return None
    except json.JSONDecodeError as e:
        print(f"  [WARN] JSON parse error in {full_path}: {e}", file=sys.stderr)
        return None


def level_index(level):
    """Numeric severity index for an alert level."""
    try:
        return ALERT_LEVELS.index(str(level).upper())
    except ValueError:
        return 0


def max_alert_level(triggers):
    """Return highest alert level among a list of trigger dicts."""
    best = "GREEN"
    for t in triggers:
        lvl = t.get("level", "GREEN")
        if level_index(lvl) > level_index(best):
            best = lvl
    return best


def check_factoring_milestones(factoring_data):
    """Check quantum RSA and ECDLP ladders (quantum track)."""
    triggers = []
    if not factoring_data:
        return triggers

    for record in factoring_data.get("rsa_ladder", []):
        if record.get("status") != "achieved":
            continue
        bits = record.get("bits", 0)
        if record.get("canary") or bits >= 512:
            triggers.append({
                "track": "quantum",
                "source": "factoring",
                "date": record.get("date"),
                "event": f"RSA-{bits} factored via quantum hardware (canary milestone)",
                "level": "RED",
                "source_url": record.get("source"),
            })
        elif bits >= 100:
            triggers.append({
                "track": "quantum",
                "source": "factoring",
                "date": record.get("date"),
                "event": f"{bits}-bit semiprime factored via quantum hardware",
                "level": "ORANGE",
                "source_url": record.get("source"),
            })

    max_ecdlp_bits = 0
    max_ecdlp_rec = None
    for record in factoring_data.get("ecdlp_ladder", []):
        if record.get("status") != "achieved":
            continue
        bits = record.get("bits", 0)
        if bits > max_ecdlp_bits:
            max_ecdlp_bits = bits
            max_ecdlp_rec = record
        if record.get("canary") or bits >= 128:
            triggers.append({
                "track": "quantum",
                "source": "factoring",
                "date": record.get("date"),
                "event": f"{bits}-bit ECDLP solved via quantum hardware (blockchain canary)",
                "level": "RED",
                "source_url": record.get("source"),
            })

    if max_ecdlp_bits >= 1 and max_ecdlp_bits < 128:
        triggers.append({
            "track": "quantum",
            "source": "factoring",
            "date": max_ecdlp_rec.get("date") if max_ecdlp_rec else None,
            "event": f"First non-trivial quantum ECDLP attack demonstrated ({max_ecdlp_bits}-bit key)",
            "level": "YELLOW",
            "source_url": max_ecdlp_rec.get("source") if max_ecdlp_rec else None,
        })

    return triggers


def check_hardware_milestones(hardware_data, fault_tolerance_data=None):
    """Check quantum hardware milestones & fault-tolerance ladder (quantum track).

    ORANGE logical-qubit threshold is explicitly LOGICAL_QUBIT_ORANGE_THRESHOLD (100),
    reconciling v1's METHODOLOGY.md (100) vs alert_checker.py (400) mismatch.
    """
    triggers = []
    if hardware_data:
        for milestone in hardware_data.get("milestones", []):
            if milestone.get("error_correction"):
                triggers.append({
                    "track": "quantum",
                    "source": "hardware",
                    "date": milestone.get("date"),
                    "event": (
                        f"{milestone.get('vendor', 'Unknown')} demonstrates "
                        f"below-threshold error correction ({milestone.get('event', '')})"
                    ),
                    "level": "YELLOW",
                    "source_url": milestone.get("source"),
                })

        max_logical = 0
        max_logical_m = None
        for milestone in hardware_data.get("milestones", []):
            lq = milestone.get("logical_qubits")
            if lq is not None and lq > max_logical:
                max_logical = lq
                max_logical_m = milestone

        target = hardware_data.get("target_logical_qubits_for_rsa2048", 4000)
        if max_logical >= target:
            triggers.append({
                "track": "quantum",
                "source": "hardware",
                "date": max_logical_m.get("date") if max_logical_m else None,
                "event": f"Logical qubit count ({max_logical}) reaches RSA-2048 target ({target})",
                "level": "RED",
                "source_url": max_logical_m.get("source") if max_logical_m else None,
            })
        elif max_logical >= LOGICAL_QUBIT_ORANGE_THRESHOLD:
            triggers.append({
                "track": "quantum",
                "source": "hardware",
                "date": max_logical_m.get("date") if max_logical_m else None,
                "event": (
                    f"Single platform reaches {max_logical} error-corrected logical qubits "
                    f"(threshold: {LOGICAL_QUBIT_ORANGE_THRESHOLD})"
                ),
                "level": "ORANGE",
                "source_url": max_logical_m.get("source") if max_logical_m else None,
            })
        elif max_logical >= 1:
            triggers.append({
                "track": "quantum",
                "source": "hardware",
                "date": max_logical_m.get("date") if max_logical_m else None,
                "event": f"Error-corrected logical qubits demonstrated ({max_logical} logical qubits; ORANGE threshold: {LOGICAL_QUBIT_ORANGE_THRESHOLD})",
                "level": "YELLOW",
                "source_url": max_logical_m.get("source") if max_logical_m else None,
            })

    if fault_tolerance_data and fault_tolerance_data.get("rungs"):
        tier = 0
        latest_rung = None
        for rung in fault_tolerance_data["rungs"]:
            if rung.get("status") == "achieved":
                tier += 1
                latest_rung = rung
            else:
                break
        if tier >= 6:
            triggers.append({
                "track": "quantum",
                "source": "fault_tolerance",
                "date": latest_rung.get("date") if latest_rung else None,
                "event": "Fault-Tolerance Ladder Tier 6/6 achieved (CRQC-class fault tolerance)",
                "level": "RED",
                "source_url": latest_rung.get("source") if latest_rung else None,
            })
        elif tier >= 4:
            triggers.append({
                "track": "quantum",
                "source": "fault_tolerance",
                "date": latest_rung.get("date") if latest_rung else None,
                "event": f"Fault-Tolerance Ladder reaches Tier {tier}/6 ({latest_rung.get('label', '')})",
                "level": "ORANGE",
                "source_url": latest_rung.get("source") if latest_rung else None,
            })
        elif tier >= 2:
            triggers.append({
                "track": "quantum",
                "source": "fault_tolerance",
                "date": latest_rung.get("date") if latest_rung else None,
                "event": f"Fault-Tolerance Ladder reaches Tier {tier}/6 ({latest_rung.get('label', '')})",
                "level": "YELLOW",
                "source_url": latest_rung.get("source") if latest_rung else None,
            })

    return triggers


def check_ai_cryptanalysis_milestones(factoring_data):
    """Compute AI & Classical Cryptanalysis track triggers directly from records.json.

    Printed decision rules (never fires on Tier 3 preprints or Tier 4 commentary):
      - RED:    evidence_tier in {confirmed_break, official_advisory, review_group}
                AND deployed_target is True AND practical_break is True.
      - ORANGE: evidence_tier in {official_advisory, review_group, confirmed_break}
                AND deployed_target is True
                AND impact_scope in {deployed_asymptotic, deployed_advisory}.
      - YELLOW: evidence_tier == confirmed_break
                AND impact_scope == standardization_candidate.
    """
    triggers = []
    if not factoring_data:
        return triggers

    for entry in factoring_data.get("ai_cryptanalysis", []):
        tier = entry.get("evidence_tier", "context")
        scope = entry.get("impact_scope", "none")
        deployed = bool(entry.get("deployed_target"))
        practical = bool(entry.get("practical_break"))

        if tier not in HIGH_CONFIDENCE_AI_TIERS:
            continue

        if deployed and practical:
            triggers.append({
                "track": "ai_classical",
                "source": "ai_cryptanalysis",
                "date": entry.get("date"),
                "event": f"Practical classical/AI break of deployed primitive: {entry.get('label', '')}",
                "level": "RED",
                "evidence_tier": tier,
                "source_url": entry.get("source"),
            })
        elif deployed and scope in ("deployed_asymptotic", "deployed_advisory"):
            triggers.append({
                "track": "ai_classical",
                "source": "ai_cryptanalysis",
                "date": entry.get("date"),
                "event": entry.get("label", "AI/classical disclosure affecting deployed cryptography"),
                "level": "ORANGE",
                "evidence_tier": tier,
                "source_url": entry.get("source"),
            })
        elif scope == "standardization_candidate" and tier == "confirmed_break":
            triggers.append({
                "track": "ai_classical",
                "source": "ai_cryptanalysis",
                "date": entry.get("date"),
                "event": f"Verified AI break of standardization-track scheme: {entry.get('label', '')}",
                "level": "YELLOW",
                "evidence_tier": tier,
                "source_url": entry.get("source"),
            })

    return triggers


def check_insurance_signals(insurance_data):
    """Check cyber insurance signals for PQC requirements (policy track, ORANGE)."""
    triggers = []
    if not insurance_data:
        return triggers

    status = insurance_data.get("status", "no_requirements")
    if status != "no_requirements":
        triggers.append({
            "track": "policy",
            "source": "insurance",
            "date": insurance_data.get("metadata", {}).get("last_updated"),
            "event": f"Cyber insurers require PQC readiness: {insurance_data.get('status_label', status)}",
            "level": "ORANGE",
        })

    for event in insurance_data.get("events", []):
        triggers.append({
            "track": "policy",
            "source": "insurance",
            "date": event.get("date"),
            "event": event.get("description", "Insurance PQC signal detected"),
            "level": "ORANGE",
            "source_url": event.get("source"),
        })

    return triggers


def check_government_milestones(policy_data):
    """Check enforceable government PQC mandates with dated deadlines (policy track, ORANGE).

    Non-enforceable guidance/advisories (enforceable=False) do not trigger here;
    technical disclosures in advisories are evaluated on the ai_classical track.
    """
    triggers = []
    if not policy_data:
        return triggers

    for mandate in policy_data.get("mandates", []):
        if not mandate.get("enforceable"):
            continue
        dated = [d for d in mandate.get("enforcement_deadlines", []) if d.get("deadline")]
        if not dated:
            continue
        earliest = min(d["deadline"] for d in dated)
        triggers.append({
            "track": "policy",
            "source": "government",
            "date": mandate.get("date"),
            "event": (
                f"{mandate.get('jurisdiction', 'Government')} mandates PQC migration "
                f"with enforcement deadlines ({mandate.get('instrument', '')}; earliest {earliest})"
            ),
            "level": "ORANGE",
            "source_url": mandate.get("source"),
        })

    return triggers


BIP_ADVANCE_STATUSES = {"proposed", "active", "final", "deployed"}


def check_live_signals(tls_data=None, btc_data=None, cirg_data=None, factoring_data=None):
    """Evaluate automated live public signals for emergency escalations."""
    triggers = []
    if tls_data:
        for target in tls_data.get("targets", []):
            if target.get("status") == "ok" and target.get("x25519_fallback_accepted") is False:
                triggers.append({
                    "track": "ai_classical",
                    "source": "tls_pqc",
                    "date": tls_data.get("metadata", {}).get("last_updated"),
                    "event": f"{target.get('host')} dropped classical X25519 TLS fallback",
                    "level": "ORANGE",
                })
    if btc_data:
        for bip in btc_data.get("bips", []):
            st = (bip.get("status") or "").strip().lower()
            if st in BIP_ADVANCE_STATUSES:
                triggers.append({
                    "track": "policy",
                    "source": "btc_pq",
                    "date": btc_data.get("metadata", {}).get("last_updated"),
                    "event": f"Bitcoin BIP-{bip.get('number')} advanced from Draft to {bip.get('status')}",
                    "level": "ORANGE",
                    "source_url": bip.get("url"),
                })
    if cirg_data and cirg_data.get("statement_count", 0) > 0:
        curated_cirg = sum(
            1
            for e in (factoring_data or {}).get("ai_cryptanalysis", [])
            if e.get("evidence_tier") == "review_group"
        )
        if cirg_data["statement_count"] > curated_cirg:
            latest = cirg_data.get("latest") or {}
            triggers.append({
                "track": "ai_classical",
                "source": "cirg_watch",
                "date": cirg_data.get("metadata", {}).get("last_updated"),
                "event": f"New CIRG statement #{latest.get('number', cirg_data['statement_count'])} published: {latest.get('title', 'Pending review')}",
                "level": "ORANGE",
                "source_url": latest.get("url"),
            })
    return triggers


def evaluate_alerts(base_dir=None, as_of=None):
    """Run deterministic multi-track evaluation and return updated status dict."""
    now = as_of or datetime.now(timezone.utc)
    status_data = load_json("data/alerts/status.json", base_dir=base_dir) or {}
    factoring_data = load_json("data/factoring/records.json", base_dir=base_dir)
    hardware_data = load_json("data/hardware/qubit_records.json", base_dir=base_dir)
    fault_tolerance_data = load_json("data/hardware/fault_tolerance.json", base_dir=base_dir)
    insurance_data = load_json("data/insurance/signals.json", base_dir=base_dir)
    policy_data = load_json("data/policy/mandates.json", base_dir=base_dir)
    tls_data = load_json("data/live_signals/tls_pqc.json", base_dir=base_dir)
    btc_data = load_json("data/live_signals/btc_pq.json", base_dir=base_dir)
    cirg_data = load_json("data/live_signals/cirg.json", base_dir=base_dir)

    baseline = status_data.get("baseline_events", [])

    # Recompute triggers purely from structured signal files (NO roadmap date time-bomb, NO sticky latch)
    computed = []
    computed.extend(check_factoring_milestones(factoring_data))
    computed.extend(check_hardware_milestones(hardware_data, fault_tolerance_data))
    computed.extend(check_ai_cryptanalysis_milestones(factoring_data))
    computed.extend(check_insurance_signals(insurance_data))
    computed.extend(check_government_milestones(policy_data))
    computed.extend(check_live_signals(tls_data, btc_data, cirg_data, factoring_data=factoring_data))

    combined = baseline + computed

    by_track = {
        "quantum": [t for t in combined if t.get("track") == "quantum"],
        "ai_classical": [t for t in combined if t.get("track") == "ai_classical"],
        "policy": [t for t in combined if t.get("track") == "policy"],
    }

    q_lvl = max_alert_level(by_track["quantum"])
    ai_lvl = max_alert_level(by_track["ai_classical"])
    pol_lvl = max_alert_level(by_track["policy"])
    computed_level = max_alert_level(combined)

    override = status_data.get("override")
    effective_level = override if override else computed_level

    # Sort combined triggered list chronologically descending (newest first)
    def sort_key(item):
        return (item.get("date") or "0000-00", level_index(item.get("level", "GREEN")))

    ordered_triggered = sorted(combined, key=sort_key, reverse=True)

    # Track summaries derived directly from current highest trigger in each track
    def summarize_track(track_triggers, fallback):
        if not track_triggers:
            return fallback
        top_lvl = max_alert_level(track_triggers)
        top_events = [t["event"] for t in sorted(track_triggers, key=sort_key, reverse=True) if t.get("level") == top_lvl]
        return "; ".join(top_events[:2])

    tracks_out = {
        "quantum": {
            "label": "Quantum Hardware",
            "level": q_lvl,
            "trigger_count": len(by_track["quantum"]),
            "summary": summarize_track(by_track["quantum"], "No quantum hardware canary milestones triggered."),
        },
        "ai_classical": {
            "label": "AI & Classical Cryptanalysis",
            "level": ai_lvl,
            "trigger_count": len(by_track["ai_classical"]),
            "summary": summarize_track(by_track["ai_classical"], "No AI/classical cryptanalysis alerts triggered."),
        },
        "policy": {
            "label": "Policy & Mandates",
            "level": pol_lvl,
            "trigger_count": len(by_track["policy"]),
            "summary": summarize_track(by_track["policy"], "No enforceable PQC mandates or insurance requirements."),
        },
    }

    out = dict(status_data)
    meta = dict(out.get("metadata", {}))
    changed = (
        status_data.get("current_level") != effective_level
        or status_data.get("tracks") != tracks_out
        or status_data.get("computed_triggers") != computed
        or status_data.get("triggered") != ordered_triggered
    )
    if changed or not meta.get("last_updated"):
        meta["last_updated"] = now.strftime("%Y-%m-%d")
    meta["last_checked"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    meta["computed_level"] = computed_level
    meta["source"] = "computed from structured signal files + baseline historical events"
    out["metadata"] = meta
    out["current_level"] = effective_level
    out["tracks"] = tracks_out
    out["computed_triggers"] = computed
    out["triggered"] = ordered_triggered
    return out


def main():
    parser = argparse.ArgumentParser(description="Compute multi-track alert levels from all signal files")
    parser.add_argument("--dry-run", action="store_true", help="Print results without writing status.json")
    args = parser.parse_args()

    out = evaluate_alerts()
    print("Alert Checker (v2 Multi-Track)")
    for key, info in out["tracks"].items():
        print(f"  [{info['level']:6s}] {info['label']} ({info['trigger_count']} triggers): {info['summary']}")
    print(f"\n  Computed overall:  {out['metadata']['computed_level']}")
    print(f"  Effective overall: {out['current_level']} (override={out.get('override')})")
    print(f"  Computed triggers: {len(out['computed_triggers'])}, Total displayed: {len(out['triggered'])}")

    if args.dry_run:
        print("\n[DRY RUN] No changes written.")
        return

    output_path = os.path.join(BASE_DIR, "data", "alerts", "status.json")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    if os.path.exists(output_path):
        try:
            with open(output_path, encoding="utf-8") as f:
                prior = json.load(f)
            same = (
                prior.get("current_level") == out.get("current_level")
                and prior.get("tracks") == out.get("tracks")
                and prior.get("computed_triggers") == out.get("computed_triggers")
                and prior.get("triggered") == out.get("triggered")
                and prior.get("watch_items") == out.get("watch_items")
            )
            prior_checked_day = str(prior.get("metadata", {}).get("last_checked", ""))[:10]
            new_checked_day = str(out["metadata"].get("last_checked", ""))[:10]
            # Freshness probes read last_checked once per UTC day without churning last_updated.
            if same and prior_checked_day == new_checked_day:
                print("\nAlert state unchanged since today's check; leaving status.json untouched.")
                return
        except (OSError, json.JSONDecodeError):
            pass

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"\nStatus written to {output_path}")


if __name__ == "__main__":
    main()
