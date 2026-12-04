#!/usr/bin/env python3
"""
Quantum Qanary - Hardware-Grounded Q-Day Distance Normalizer (v2)

Computes a composite distance estimate (in years) to a Cryptographically
Relevant Quantum Computer (CRQC) from six observable hardware and ecosystem
components — anchored on demonstrated hardware capability gaps rather than
vendor roadmap countdowns.

Design invariants:
  1. Uses actual bit-lengths (21 = 5-bit integer -> 21.1% of 2048-bit log2),
     never integer magnitudes as bits.
  2. Incorporates BOTH RSA factoring (2048-bit) and ECDLP (256-bit) ladders,
     taking whichever cryptographic target is further along.
  3. Enforces a physical fault-tolerance floor by rung tier so calendar drift
     never collapses the estimate toward 0 while hardware remains far from CRQC.
  4. Bounds vendor roadmap consensus to a +/-15% adjustment rather than letting
     marketing target years serve as a countdown timer.
  5. Prints all assumptions and sensitivity bounds in the JSON output so every
     downstream dashboard label is auditable.

Usage:
  python normalizers/qday_distance.py
  python normalizers/qday_distance.py --dry-run
"""

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Scale constant: years from 0% capability to CRQC under baseline trajectory
BASELINE_SPAN_YEARS = 15.0

# Physical fault-tolerance floors (years) by consecutive achieved ladder tier (0-6).
# Prevents calendar drift from collapsing Q-Day while foundational QEC rungs remain unachieved.
FT_TIER_FLOORS = {
    0: 8.0,  # No below-threshold QEC
    1: 6.0,  # Below-threshold memory only
    2: 4.0,  # Fault-tolerant logical magic states prepared, no scalable non-Clifford circuit
    3: 3.0,  # Break-even logical non-Clifford gate in scalable QEC
    4: 2.0,  # Algorithm-grade magic states (<=1e-6 error)
    5: 1.0,  # Magic-state-fed logical computation (>=100 non-Clifford gates)
    6: 0.0,  # CRQC-class fault tolerance demonstrated
}

# Component weights (must sum to 1.0)
WEIGHTS = {
    "algorithmic": 0.25,     # max(RSA log2 progress, ECDLP log2 progress)
    "logical_qubits": 0.25,  # log2(current + 1) / log2(4000 + 1)
    "fault_tolerance": 0.25, # 6-rung fault-tolerance ladder score (0-100%)
    "divincenzo": 0.10,      # Leading platform core DiVincenzo score / 15
    "investment": 0.05,      # YoY global quantum funding momentum
    "roadmap_consensus": 0.10,  # Bounded vendor/government roadmap adjustment
}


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


def compute_factoring_component(factoring_data):
    """Compute algorithmic breakthrough progress across RSA and ECDLP ladders.

    Weight: 25%
    Uses log2 bit-length scale on both ladders:
      - RSA: current achieved bits vs 2048-bit target (5 bits for 21 -> 21.1%)
      - ECDLP: current achieved bits vs 256-bit secp256k1 target (6 bits -> 32.3%)
    Active algorithmic progress = max(rsa_progress_pct, ecdlp_progress_pct).
    """
    rsa_target = 2048
    ecdlp_target = 256
    rsa_bits = 0
    rsa_value = None
    ecdlp_bits = 0

    if factoring_data:
        for record in factoring_data.get("rsa_ladder", []):
            if record.get("status") == "achieved":
                bits = record.get("bits", 0)
                if bits >= rsa_bits:
                    rsa_bits = bits
                    rsa_value = record.get("value")
        for record in factoring_data.get("ecdlp_ladder", []):
            if record.get("status") == "achieved":
                ecdlp_bits = max(ecdlp_bits, record.get("bits", 0))

    rsa_pct = round((math.log2(rsa_bits) / math.log2(rsa_target)) * 100, 1) if rsa_bits > 0 else 0.0
    ecdlp_pct = round((math.log2(ecdlp_bits) / math.log2(ecdlp_target)) * 100, 1) if ecdlp_bits > 0 else 0.0
    combined_pct = max(rsa_pct, ecdlp_pct)
    leading_ladder = "ECDLP" if ecdlp_pct >= rsa_pct and ecdlp_bits > 0 else "RSA"

    return {
        "weight": WEIGHTS["algorithmic"],
        "current_bits": rsa_bits,
        "current_value": rsa_value,
        "target_bits": rsa_target,
        "rsa_progress_pct": rsa_pct,
        "ecdlp_current_bits": ecdlp_bits,
        "ecdlp_target_bits": ecdlp_target,
        "ecdlp_progress_pct": ecdlp_pct,
        "leading_ladder": leading_ladder,
        "progress_pct": combined_pct,
    }


def compute_logical_qubits_component(hardware_data):
    """Compute logical qubit progress against RSA-2048 (~4,000) and ECDLP-256 (~1,500) targets.

    Weight: 25%
    Uses log2(current + 1) / log2(target + 1). Primary target remains 4,000 logical
    qubits (RSA-2048) for continuity, with ECDLP-256 (~1,500) reported alongside.
    """
    target_rsa = 4000
    target_ecdlp = 1500
    max_logical = 0

    if hardware_data:
        target_rsa = hardware_data.get("target_logical_qubits_for_rsa2048", 4000)
        for milestone in hardware_data.get("milestones", []):
            lq = milestone.get("logical_qubits")
            if lq is not None and lq > max_logical:
                max_logical = lq

    progress_pct = round((math.log2(max_logical + 1) / math.log2(target_rsa + 1)) * 100, 1) if max_logical > 0 else 0.0
    ecdlp_progress_pct = round((math.log2(max_logical + 1) / math.log2(target_ecdlp + 1)) * 100, 1) if max_logical > 0 else 0.0

    return {
        "weight": WEIGHTS["logical_qubits"],
        "current": max_logical,
        "target": target_rsa,
        "ecdlp_target": target_ecdlp,
        "progress_pct": progress_pct,
        "ecdlp_progress_pct": ecdlp_progress_pct,
    }


def compute_error_correction_component(fault_tolerance_data, hardware_data=None):
    """Compute fault-tolerance progress from the 6-rung ladder.

    Weight: 25%
    Tier = consecutive achieved rungs from rung 1 (a partial rung stops the count).
    Score = (achieved + 0.5 * partial) / total_rungs * 100.
    Also determines the physical floor (years) in FT_TIER_FLOORS.
    """
    if fault_tolerance_data and fault_tolerance_data.get("rungs"):
        rungs = fault_tolerance_data["rungs"]
        max_tier = len(rungs)
        tier = 0
        tier_label = "No below-threshold error correction"
        for rung in rungs:
            if rung.get("status") == "achieved":
                tier += 1
                tier_label = rung.get("label", tier_label)
            else:
                break

        points = sum(
            1.0 if r.get("status") == "achieved" else (0.5 if r.get("status") == "partial" else 0.0)
            for r in rungs
        )
        score = round((points / max_tier) * 100, 1) if max_tier else 0.0
        floor_years = FT_TIER_FLOORS.get(tier, FT_TIER_FLOORS[0])

        return {
            "weight": WEIGHTS["fault_tolerance"],
            "below_threshold_demonstrated": tier >= 1,
            "tier": tier,
            "max_tier": max_tier,
            "tier_label": tier_label,
            "score": score,
            "floor_years": floor_years,
            "rungs": rungs,
        }

    # Fallback if ladder missing
    below = False
    if hardware_data:
        below = any(m.get("error_correction") for m in hardware_data.get("milestones", []))
    tier = 1 if below else 0
    return {
        "weight": WEIGHTS["fault_tolerance"],
        "below_threshold_demonstrated": below,
        "tier": tier,
        "max_tier": 6,
        "tier_label": "Below-threshold error correction" if below else "No below-threshold error correction",
        "score": round((tier / 6) * 100, 1),
        "floor_years": FT_TIER_FLOORS[tier],
        "rungs": [],
    }


def compute_divincenzo_component(divincenzo_data):
    """Compute DiVincenzo hardware viability score from leading platform.

    Weight: 10%
    """
    if not divincenzo_data or not divincenzo_data.get("vendors"):
        return {
            "weight": WEIGHTS["divincenzo"],
            "leading_vendor": "Unknown",
            "core_score": 0,
            "max_score": 15,
            "progress_pct": 0.0,
        }

    core_criteria = ["C1", "C2", "C3", "C4", "C5"]
    status_scores = {"not_demonstrated": 0, "partial": 1, "demonstrated": 2, "scalable": 3}

    best_vendor = "Unknown"
    best_score = 0
    max_score = len(core_criteria) * 3

    for vendor in divincenzo_data["vendors"]:
        assessments = vendor.get("assessments", {})
        score = sum(
            status_scores.get(assessments.get(c, {}).get("status", "not_demonstrated"), 0)
            for c in core_criteria
        )
        if score > best_score:
            best_score = score
            best_vendor = vendor.get("name", "Unknown")

    return {
        "weight": WEIGHTS["divincenzo"],
        "leading_vendor": best_vendor,
        "core_score": best_score,
        "max_score": max_score,
        "progress_pct": round((best_score / max_score) * 100, 1),
    }


def compute_investment_component(funding_data):
    """Compute global quantum investment momentum component.

    Weight: 5%
    Maps YoY growth rate cleanly into a 0-100% momentum score.
    """
    if not funding_data or not funding_data.get("annual"):
        return {
            "weight": WEIGHTS["investment"],
            "yoy_growth_pct": 0.0,
            "accelerating": False,
            "progress_pct": 50.0,
        }

    annual = sorted(funding_data["annual"], key=lambda x: x["year"])
    if len(annual) < 2:
        return {
            "weight": WEIGHTS["investment"],
            "yoy_growth_pct": 0.0,
            "accelerating": False,
            "progress_pct": 50.0,
        }

    latest = annual[-1]["total"]
    prev = annual[-2]["total"]
    yoy_growth = round(((latest - prev) / prev) * 100, 1) if prev > 0 else 0.0

    accelerating = False
    if len(annual) >= 3 and annual[-3]["total"] > 0:
        prev_growth = ((prev - annual[-3]["total"]) / annual[-3]["total"]) * 100
        accelerating = yoy_growth > prev_growth

    # Map -10%..+40% growth into 20%..100% bounded momentum score
    momentum = max(20.0, min(100.0, round(40.0 + yoy_growth * 1.5, 1)))

    return {
        "weight": WEIGHTS["investment"],
        "yoy_growth_pct": yoy_growth,
        "accelerating": accelerating,
        "progress_pct": momentum,
    }


def compute_roadmap_component(roadmap_data, current_year):
    """Compute status-weighted vendor/government fault-tolerant roadmap consensus.

    Weight: 10% (bounded secondary adjustment, NEVER the base countdown).
    Adjustment factor is strictly clamped to [0.85, 1.15] so marketing roadmaps
    can compress or extend the hardware estimate by at most 15%.
    """
    default = {
        "weight": WEIGHTS["roadmap_consensus"],
        "avg_target_year": current_year + 5,
        "years_out": 5,
        "adjustment": 1.0,
        "count": 0,
    }
    if not roadmap_data:
        return default

    status_weights = {"in_progress": 3.0, "active": 2.0, "announced": 1.5, "roadmap": 1.0}
    weighted_sum = 0.0
    weight_total = 0.0
    count = 0

    for commitment in roadmap_data.get("commitments", []):
        target_year = commitment.get("target_year")
        if target_year is None:
            continue
        comm_text = commitment.get("commitment", "").lower()
        if "migration" in comm_text or "federal" in comm_text:
            continue
        w = status_weights.get(commitment.get("status", "roadmap"), 1.0)
        weighted_sum += target_year * w
        weight_total += w
        count += 1

    if weight_total == 0:
        return default

    avg_year = round(weighted_sum / weight_total)
    years_out = avg_year - current_year

    # Bounded adjustment: near-term roadmaps (<= 4 yr) nudge down to 0.85; distant (>= 10 yr) nudge up to 1.15.
    # Crucially, even if avg_year <= current_year (past-due marketing targets), adjustment stays floored at 0.85
    # and NEVER collapses the hardware estimate toward 0.
    if years_out <= 4:
        adjustment = 0.85
    elif years_out <= 7:
        adjustment = round(0.85 + (years_out - 4) * 0.05, 3)  # 0.85..1.00
    else:
        adjustment = min(1.15, round(1.00 + (years_out - 7) * 0.05, 3))

    return {
        "weight": WEIGHTS["roadmap_consensus"],
        "avg_target_year": avg_year,
        "years_out": max(0, years_out),
        "adjustment": adjustment,
        "count": count,
    }


def compute_qday_estimate(factoring, qubits, roadmap, error_corr, investment, divincenzo):
    """Compute hardware-grounded Q-Day distance estimate in years.

    Formula (printed on dashboard & METHODOLOGY.md):
      1. Capability Index = weighted average of demonstrated hardware/ecosystem progress:
           algorithmic (25%) + logical_qubits (25%) + fault_tolerance (25%)
           + divincenzo (10%) + investment (5%) + roadmap_pressure (10%)
         Wait: roadmap is applied cleanly as a bounded adjustment [0.85, 1.15] on
         the remaining hardware capability gap (weights over the 5 hardware/ecosystem
         pillars normalized to 1.0 so no double counting):
           hw_weights = 0.25 + 0.25 + 0.25 + 0.10 + 0.05 = 0.90
           capability_index = weighted_progress / 0.90
      2. Raw hardware estimate = BASELINE_SPAN_YEARS * (1 - capability_index) * roadmap.adjustment
      3. Enforce physical fault-tolerance floor:
           midpoint = round(max(error_corr.floor_years, raw_estimate), 1)
      4. Uncertainty range: +/- 30% of midpoint (min +/- 1.5 yr spread -> 3 yr total width)
           low  = max(1, round(midpoint - half_spread))
           high = max(low + 2, round(midpoint + half_spread))
    """
    hw_weight_sum = (
        factoring["weight"]
        + qubits["weight"]
        + error_corr["weight"]
        + divincenzo["weight"]
        + investment["weight"]
    )
    weighted_progress = (
        (factoring["progress_pct"] / 100.0) * factoring["weight"]
        + (qubits["progress_pct"] / 100.0) * qubits["weight"]
        + (error_corr["score"] / 100.0) * error_corr["weight"]
        + (divincenzo["progress_pct"] / 100.0) * divincenzo["weight"]
        + (investment["progress_pct"] / 100.0) * investment["weight"]
    )
    capability_index = round(weighted_progress / hw_weight_sum, 4) if hw_weight_sum > 0 else 0.0

    raw_years = BASELINE_SPAN_YEARS * (1.0 - capability_index) * roadmap["adjustment"]
    floor_years = error_corr["floor_years"]
    floor_binding = raw_years < floor_years
    midpoint = round(max(floor_years, raw_years), 1)

    # Sensitivity: always evaluate explicit 0.85x / 1.00x / 1.15x roadmap multipliers
    optimistic_mid = round(max(floor_years, BASELINE_SPAN_YEARS * (1.0 - capability_index) * 0.85), 1)
    neutral_mid = round(max(floor_years, BASELINE_SPAN_YEARS * (1.0 - capability_index) * 1.0), 1)
    conservative_mid = round(max(floor_years, BASELINE_SPAN_YEARS * (1.0 - capability_index) * 1.15), 1)

    half_spread = max(1.5, midpoint * 0.30)
    low_years = max(1, round(midpoint - half_spread))
    high_years = max(low_years + 2, round(midpoint + half_spread))
    if floor_years == 0.0 and capability_index >= 0.95:
        low_years = 0
        high_years = 1

    return {
        "low_years": low_years,
        "high_years": high_years,
        "midpoint_years": midpoint,
        "capability_index_pct": round(capability_index * 100, 1),
        "raw_hardware_years": round(raw_years, 1),
        "fault_tolerance_floor_years": floor_years,
        "floor_binding": floor_binding,
        "sensitivity": {
            "optimistic_roadmap_mid": optimistic_mid,
            "neutral_roadmap_mid": neutral_mid,
            "conservative_roadmap_mid": conservative_mid,
        },
        "assumptions": [
            f"15-year physics-to-CRQC baseline span scaled by remaining hardware capability gap ({round((1 - capability_index) * 100, 1)}% remaining).",
            f"Physical fault-tolerance floor of {floor_years:.0f} yr at Tier {error_corr['tier']}/{error_corr['max_tier']} prevents calendar collapse without QEC breakthroughs.",
            f"Vendor roadmaps (avg {roadmap['avg_target_year']}) are bounded to +/-15% adjustment ({roadmap['adjustment']}x), never a countdown.",
            "Classical/AI cryptanalysis threats are tracked separately and do not move the quantum hardware clock.",
        ],
    }


def compute_all(base_dir=None, as_of=None):
    """Run full composite computation and return output dict."""
    now = as_of or datetime.now(timezone.utc)
    current_year = now.year
    date_str = now.strftime("%Y-%m-%d")

    factoring_data = load_json("data/factoring/records.json", base_dir=base_dir)
    hardware_data = load_json("data/hardware/qubit_records.json", base_dir=base_dir)
    roadmap_data = load_json("data/roadmaps/commitments.json", base_dir=base_dir)
    funding_data = load_json("data/funding/investments.json", base_dir=base_dir)
    divincenzo_data = load_json("data/hardware/divincenzo.json", base_dir=base_dir)
    fault_tolerance_data = load_json("data/hardware/fault_tolerance.json", base_dir=base_dir)

    factoring = compute_factoring_component(factoring_data)
    qubits = compute_logical_qubits_component(hardware_data)
    roadmap = compute_roadmap_component(roadmap_data, current_year=current_year)
    error_corr = compute_error_correction_component(fault_tolerance_data, hardware_data)
    investment = compute_investment_component(funding_data)
    divincenzo = compute_divincenzo_component(divincenzo_data)

    estimate = compute_qday_estimate(factoring, qubits, roadmap, error_corr, investment, divincenzo)

    return {
        "metadata": {
            "last_updated": date_str,
            "model_version": "2.0-hardware-grounded",
        },
        "estimate": estimate,
        "post_ai_horizon": {
            "label": "Months to Quarters (Non-Quantum Path)",
            "target_year": 2030,
            "target_date": "2030-12-31",
            "target_decimal_year": 2031.0,
            "benchmark": "EO 14412 federal key-establishment mandate (2030-12-31) + Cloudflare 2027 full-PQ target + Dec 2026 NSA immediate-transition advisory",
            "note": "Classical AI-assisted cryptanalysis does not wait for fault-tolerant quantum hardware. Measured separately from the hardware Q-Day window.",
        },
        "components": {
            "factoring": factoring,
            "logical_qubits": qubits,
            "error_correction": error_corr,
            "divincenzo": divincenzo,
            "roadmap_consensus": roadmap,
            "investment": investment,
        },
        "caveat": (
            "Hardware Q-Day reflects demonstrated quantum capability gaps with a physical fault-tolerance floor. "
            "AI-assisted classical cryptanalysis is tracked separately — breakthroughs can compress cryptographic timelines without waiting for quantum hardware."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="Compute hardware-grounded Q-Day distance estimate")
    parser.add_argument("--dry-run", action="store_true", help="Print results without writing to file")
    args = parser.parse_args()

    output = compute_all()
    est = output["estimate"]
    comps = output["components"]

    print("Q-Day Distance Estimator (v2 Hardware-Grounded)")
    print(f"  Algorithmic:     RSA {comps['factoring']['current_bits']}-bit ({comps['factoring']['rsa_progress_pct']}%) | ECDLP {comps['factoring']['ecdlp_current_bits']}-bit ({comps['factoring']['ecdlp_progress_pct']}%) -> {comps['factoring']['progress_pct']}%")
    print(f"  Logical Qubits:  {comps['logical_qubits']['current']} / {comps['logical_qubits']['target']} ({comps['logical_qubits']['progress_pct']}%)")
    print(f"  Fault Tolerance: Tier {comps['error_correction']['tier']}/{comps['error_correction']['max_tier']} ({comps['error_correction']['score']}%, floor {comps['error_correction']['floor_years']}y)")
    print(f"  DiVincenzo:      {comps['divincenzo']['leading_vendor']} {comps['divincenzo']['core_score']}/{comps['divincenzo']['max_score']} ({comps['divincenzo']['progress_pct']}%)")
    print(f"  Roadmap Adj:     avg {comps['roadmap_consensus']['avg_target_year']} -> {comps['roadmap_consensus']['adjustment']}x (bounded +/-15%)")
    print(f"  Investment:      {comps['investment']['yoy_growth_pct']}% YoY (score {comps['investment']['progress_pct']}%)")
    print(f"\n  Q-Day Estimate:  {est['low_years']}-{est['high_years']} years (midpoint {est['midpoint_years']} yr, capability {est['capability_index_pct']}%)")

    if args.dry_run:
        print("\n[DRY RUN] No changes written.")
        return

    output_dir = os.path.join(BASE_DIR, "data", "composite")
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, "qday_distance.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    print(f"\nOutput written to {output_path}")


if __name__ == "__main__":
    main()
