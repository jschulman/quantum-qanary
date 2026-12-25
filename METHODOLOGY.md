# Methodology (v2 — Dual-Track Hardware & Post-AI Model)

How **The Quantum Qanary** computes multi-track alert levels, hardware-grounded Q-Day distance estimates, evidentiary tiers, and blockchain migration race verdicts.

Every label and alert on the dashboard is **computed from stated, auditable rules**, never asserted as editorial opinion.

---

## 1. Multi-Track Alert System

The overall alert level is `max(Quantum Hardware, AI & Classical Cryptanalysis, Policy & Mandates)`, computed deterministically by `collectors/alert_checker.py` from structured signal files plus historical baseline events. Computed triggers are regenerated from scratch on every run (eliminating sticky one-way latches).

### Track 1 — Quantum Hardware (`data/factoring/records.json`, `data/hardware/*`)
- **GREEN:** No quantum milestones beyond 5-bit factoring (`21 = 3 × 7`) and no below-threshold error correction.
- **YELLOW:** Below-threshold error correction demonstrated (Google Willow, Dec 2024), Fault-Tolerance Ladder Tier 2–3 achieved (magic states), error-corrected logical qubits demonstrated (`1–99`), or first non-trivial quantum ECDLP attack demonstrated (6-bit key, Sep 2025; the April 2026 15-bit claim was refuted and is not counted).
- **ORANGE:** Any of:
  - Quantum factoring reaches `>= 100-bit` semiprime.
  - Single platform demonstrates **`>= 100` error-corrected logical qubits** (aligned with DOE Quantum Genesis Q Tier 1; QuEra currently stands at 96).
  - Fault-Tolerance Ladder reaches **Tier 4/6** (algorithm-grade `<= 1e-6` T-states) or **Tier 5/6** (`>= 100` logical non-Clifford gates).
- **RED:** RSA-512 factored via quantum hardware, 128-bit ECDLP solved via quantum hardware, `>= 4,000` logical qubits demonstrated, or Fault-Tolerance Tier 6/6 (CRQC-class).

### Track 2 — AI & Classical Cryptanalysis (`ai_cryptanalysis` in `data/factoring/records.json` + live TLS probes)
Entries carry an explicit **Evidentiary Tier** so official advisories and confirmed breaks are never conflated with unreviewed preprints or commentary:

| Tier | Values | Can Trigger Alerts? |
|---|---|---|
| **Tier 1 · Official / Confirmed** | `official_advisory`, `review_group`, `confirmed_break` | **Yes** |
| **Tier 2 · Industry Mobilization** | `industry_action` | Context / tracking |
| **Tier 3 · Unreviewed Preprint** | `preprint` | Never triggers |
| **Tier 4 · Expert Commentary** | `commentary` | Never triggers |

**Computed rules (`check_ai_cryptanalysis_milestones()` + `check_live_signals()`):**
- **YELLOW:** Tier 1 `confirmed_break` against a standardization-track candidate (`deployed_target: false`, e.g., HAWK-256, July 2026).
- **ORANGE:** Tier 1 (`official_advisory`, `review_group`, `confirmed_break`) disclosure affecting a **deployed or NIST-standardized primitive** (`deployed_target: true`, `impact_scope` in `{deployed_asymptotic, deployed_advisory}` — e.g., CIRG Statement 1 on module lattices, Nov 30, 2026; NSA/CISA/ONCD Dec 2, 2026 advisory), **or** a live public edge TLS probe showing `cloudflare.com` or `www.google.com` dropped classical `X25519` fallback.
- **RED:** Tier 1 confirmed **practical key recovery** against any deployed primitive (`deployed_target: true`, `practical_break: true`).

### Track 3 — Policy & Mandates (`data/policy/mandates.json`, `data/insurance/signals.json`, `data/live_signals/btc_pq.json`)
- **YELLOW:** Final NIST PQC standards published (Aug 2024) or major blockchain PQ team formed (Jan 2026).
- **ORANGE:** Enforceable government PQC migration mandate carrying at least one dated enforcement deadline (US EO 14412 + OMB M-26-15, June 2026: 2030/2031 HVA deadlines, 2035 full federal), cyber insurance carriers requiring PQC readiness, or Bitcoin BIP-360/BIP-361 advancing out of `Draft` status.

### Manual Override
Setting `override` in `data/alerts/status.json` to a non-null level forces the overall display level while preserving the computed per-track levels in metadata. Set `override: null` (default) to use computed status.

---

## 2. Hardware-Grounded Q-Day Distance Estimate (v2)

The v1 model anchored directly on `vendor_target_year - current_year`, which caused calendar drift to collapse the estimate toward zero by 2029 even without hardware progress, and stored integer `21` as `21 bits` instead of `5 bits`.

**v2 (`normalizers/qday_distance.py`) fixes both and grounds the estimate in demonstrated capability gaps:**

| Component | Weight | What It Measures |
|---|---|---|
| **Algorithmic Progress** | 25% | `max(RSA log₂ bits / log₂ 2048, ECDLP log₂ bits / log₂ 256)`. True bit-lengths: `15` = 4-bit, `21` = 5-bit (`21.1%`), 6-bit ECDLP (`32.3%`). |
| **Logical Qubits** | 25% | `log₂(current + 1) / log₂(4000 + 1)` vs RSA-2048 target (with ECDLP-256 ~1,500 target reported alongside). |
| **Fault-Tolerance Ladder** | 25% | 6-rung ladder score (`(achieved + 0.5 × partial) / 6`) AND physical floor in years. |
| **DiVincenzo Viability** | 10% | Leading platform core score across C1–C5 (`0–15`). |
| **Roadmap Adjustment** | 10% | Bounded secondary multiplier in `[0.85, 1.15]` from status-weighted vendor/gov roadmaps. Never a countdown. |
| **Investment Momentum** | 5% | Bounded YoY global quantum funding momentum score. |

### Formula & Physical Fault-Tolerance Floor
The five hardware/ecosystem pillars carry nominal weights summing to `0.90` and are renormalized to `1.0` inside `capability_index` (effective shares: Algorithmic `27.8%`, Logical Qubits `27.8%`, Fault Tolerance `27.8%`, DiVincenzo `11.1%`, Investment `5.6%`). The remaining `10%` nominal component (`roadmap_consensus`) acts as a bounded `[0.85, 1.15]` multiplier on the remaining capability gap rather than a countdown:

```text
capability_index = (0.25*alg + 0.25*lq + 0.25*ft + 0.10*dv + 0.05*inv) / 0.90
raw_years        = 15.0 × (1 - capability_index) × clamp(roadmap_adj, 0.85, 1.15)
midpoint         = max(FT_TIER_FLOOR[tier], raw_years)
half_spread      = max(1.5, 0.30 × midpoint)
range            = [max(1, round(midpoint - half_spread)), max(low + 2, round(midpoint + half_spread))]
```

**Physical Fault-Tolerance Floors (`FT_TIER_FLOORS`):**
- Tier 0 (No below-threshold QEC): `8.0 yr`
- Tier 1 (Below-threshold memory): `6.0 yr`
- Tier 2 (Logical magic states prepared): **`4.0 yr`** *(current)*
- Tier 3 (Scalable break-even logical non-Clifford gate): `3.0 yr`
- Tier 4 (Algorithm-grade `<= 1e-6` T-states): `2.0 yr`
- Tier 5 (`>= 100` logical non-Clifford gates in circuit): `1.0 yr`
- Tier 6 (CRQC-class fault tolerance): `0.0 yr`

The model prints all assumptions and its sensitivity band (`optimistic 0.85x / neutral 1.00x / conservative 1.15x`) directly on the dashboard.

---

## 3. Separate Post-AI / Classical Horizon & Crypto-Agility

Classical AI-assisted cryptanalysis does not wait for fault-tolerant qubits. The dashboard therefore tracks:
1. **Post-AI / Federal Migration Benchmark (`2030`):** Anchored on EO 14412 HVA key-establishment deadlines (end-2030), Cloudflare's accelerated 2027 full-PQ target, and the Dec 2, 2026 NSA immediate-transition advisory.
2. **Crypto-Agility & Defense-in-Depth:** Following CIRG Statement 1's recommendation to combine hybrids with non-lattice backup schemes, the PQC Adoption Matrix tracks both **Deployment Mode** (`Hybrid PQ`, `Opt-in`, `Classical Only`) and **Crypto-Agility / Diversity** (`Hybrid ECC+Lattice`, hash-based `SLH-DSA` / Merkle Tree Certs).

---

## 4. Blockchain Migration Race

Chains with dated roadmaps or explicit best-case projections (Solana, Ethereum, Bitcoin) are evaluated automatically against **both** the Quantum Hardware window and the 2030 Post-AI/Federal benchmark. Checkpoints whose due dates pass automatically turn `overdue`. For Bitcoin (no activation date), an opponent-generous best case (`1 year to activation + 5 years BIP-361 phase-out`) is printed on the card and evaluated automatically.

---

## 5. Mosca's Theorem Calculator

Implements `X + Y > Z`, where `X` is data shelf life, `Y` is migration time, and `Z` is time to cryptographic break (with presets for both Hardware Q-Day and Post-AI / EO 14412). The deadline to start is `Z - X - Y`, so whenever `X + Y > Z`, the shortfall is always `(X + Y) - Z`.

---

## 6. Automated Public Telemetry & Verification

All collectors use Python 3.11+ standard library only and preserve prior verified snapshots on network error:
- `collectors/arxiv_quantum.py` — Daily arXiv `quant-ph` / `cs.CR` monthly counts (closed-month caching). `last_checked` (last successful run), `last_updated` (counts last changed) and `newest_paper_date` are recorded separately; freshness is judged on `last_checked`, because arXiv announces nothing over weekends and holidays. Zero rule: a 0 for a month with 2 or more stored papers is treated as a bad reply and fails the run; a month with 1 stored paper may drop to 0 (withdrawal). All dates come from one UTC clock reading per run, and counts from a mock file are never reused.
- `collectors/tls_pqc.py` — Daily pure-Python TLS 1.3 handshake probes (`cloudflare.com`, `www.google.com`) verifying `X25519MLKEM768` and `X25519` fallback.
- `collectors/btc_pq_status.py` — Daily public check of `bitcoin/bips` (BIP-360, BIP-361 status) and open `bitcoin/bitcoin` P2MR/BIP-360 PRs.
- `collectors/cirg_watch.py` — Daily check of `https://cirg.org/` published statements.
- `collectors/ecdlp_pairings.py` — Daily check of the 17-curve pairing-friendly ladder at `https://ecdlp.live/llms.txt` and `https://ecdlp.live/feed.xml` (scoped to records, `>=64-bit` breaks, and canary alerts; surfaces as Tier 3 register context without auto-triggering alert levels).
- `collectors/github_pqc.py` — Weekly PQC library & topic repo counts (closed-month caching, fail-loud).

All data is public. No proprietary or classified sources are used.

---

## 7. What Changed: v1 → v2 (December 2026)

1. **Fixed factoring bit-length bug:** Integer `15 = 3 × 5` and `21 = 3 × 7` are now stored as their true bit-lengths (`4` and `5` bits) rather than `15` and `21` bits, correcting RSA log₂ factoring progress from `39.9%` to `21.1%`.
2. **Hardware-grounded Q-Day model (`2–4 yr` → `4–8 yr`):** v1 anchored directly on `vendor_target_year - current_year`, which artificially compressed the estimate to `2.6` years and would collapse toward `0` by 2029 without hardware progress. v2 anchors on demonstrated capability gaps (RSA + ECDLP + logical qubits + 6-rung fault tolerance + DiVincenzo) with a physical fault-tolerance floor (`4.0 yr` at Tier 2/6) and bounded `±15%` roadmap adjustment.
3. **Multi-track computed alerts & AI/Classical track:** Removed the undocumented vendor-roadmap date auto-trigger (which would have fired ORANGE on IonQ's 2027 target date), reconciled the logical-qubit ORANGE threshold to `100` across code and docs, eliminated sticky one-way triggers, and wired `ai_cryptanalysis` into `alert_checker.py` with explicit 4-tier evidentiary badges so CIRG Statement 1 and the Dec 2 NSA/CISA/ONCD advisory compute ORANGE automatically.
4. **Crypto-agility & Mosca calculator fix:** Upgraded the PQC Adoption Matrix to distinguish hybrid and non-lattice/hash-based diversity, expanded the Migration Race to 3 chains (Solana vs Ethereum vs Bitcoin), and fixed the Mosca calculator shortfall bug (`(X + Y) - Z`, crediting PR #1).

