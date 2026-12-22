# The Quantum Qanary

Public, evidence-driven dashboard monitoring **quantum computing hardware** and **AI-assisted classical cryptanalysis** threats to modern cryptography.

**Live dashboard:** [jschulman.github.io/quantum-qanary](https://jschulman.github.io/quantum-qanary)

## What This Tracks

| Signal | Source | Update Mode |
|---|---|---|
| Multi-Track Alert Status | Computed across Quantum Hardware, AI/Classical, and Policy tracks (`collectors/alert_checker.py`) | Daily / Weekly |
| Live Public Telemetry | Direct TLS 1.3 PQ probes (`cloudflare.com`, `www.google.com`), Bitcoin BIP-360/361 & Core PRs, CIRG statements (`cirg.org`) | Automated Daily |
| Hardware-Grounded Q-Day Window | Dual-ladder RSA + ECDLP, logical qubits, 6-rung fault-tolerance floor, DiVincenzo, bounded roadmaps (`normalizers/qday_distance.py`) | Weekly / On edit |
| Canary Ladders & Tiered AI Register | Quantum RSA/ECDLP/Fault-Tolerance ladders + 4-tier AI & Classical Cryptanalysis register | Curated on event |
| Blockchain Migration Race | Solana vs Ethereum vs Bitcoin computed against Q-Day and 2030 Post-AI/EO 14412 benchmarks | Curated on event |
| PQC Adoption & Crypto-Agility Matrix | Platform deployment status, hybrid mode, and non-lattice/hash-based diversity | Curated on event |
| Policy Mandates & Insurance Watch | Enforceable federal mandates (EO 14412), NSA/CISA/ONCD advisories, cyber insurance underwriting watch | Curated on event |
| Context Signals | Global quantum funding, arXiv monthly velocity (daily), GitHub PQC activity (weekly) | Curated + Automated |
| Mosca's Theorem Calculator | Interactive `X + Y > Z` tool with Hardware Q-Day and Post-AI/EO 14412 presets | Interactive |

## Architecture

Zero build step, zero third-party Python dependencies (Python 3.11+ stdlib only):

```text
collectors/
  arxiv_quantum.py      Daily arXiv monthly paper counts (closed-month cache)
  tls_pqc.py            Daily pure-Python TLS 1.3 PQ handshake & X25519 fallback probe
  btc_pq_status.py      Daily Bitcoin BIP-360/361 header & Core PR status
  cirg_watch.py         Daily Cryptography Incident Review Group statement watcher
  ecdlp_pairings.py     Daily ecdlp.live pairing-friendly curve ladder (records & >=64-bit breaks)
  github_pqc.py         Weekly GitHub PQC repo & topic velocity (closed-month cache)
  alert_checker.py      Multi-track alert engine (Quantum / AI-Classical / Policy)
normalizers/
  qday_distance.py      Hardware-grounded Q-Day distance model with FT tier floor
scripts/
  sync_docs_data.py     Deterministic data/ -> docs/data/ sync + --check parity gate
data/                   Canonical curated & collected JSON files
docs/                   Static GitHub Pages dashboard (HTML, CSS, vanilla JS + Chart.js)
tests/                  Offline unittest suite (run in CI on every push & PR)
.github/workflows/      ci.yml (tests + parity), daily.yml, weekly.yml, monthly.yml
```

## Updating Curated Data & Running Tests

```bash
# Recompute alerts and Q-Day window after editing any data/*.json file
python3 collectors/alert_checker.py
python3 normalizers/qday_distance.py

# Sync all canonical data/ files to docs/data/
python3 scripts/sync_docs_data.py

# Run the full offline test suite and sync parity check (enforced in CI)
python3 -m unittest discover -s tests -v
python3 scripts/sync_docs_data.py --check

# Local dashboard preview
python3 -m http.server 8000 --directory docs
```

## Methodology

See [METHODOLOGY.md](METHODOLOGY.md) for the full alert decision rules, evidentiary tiers, hardware-grounded Q-Day formula, physical fault-tolerance floors, and Mosca math.

## License

MIT
