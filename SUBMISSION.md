# Yubi Coding Challenge — Problem 1 Submission Summary

- **Problem:** High-Precision Bond Pricing Engine
- **Candidate:** Kasak Jajodia
- **Registration No.:** `23BCG10018`
- **Institution:** Vellore Institute of Technology
- **Submission Date:** December 6, 2026

---

## 1. Repository & Commit Reference

| Field | Value |
|---|---|
| **GitHub Repository** | `https://github.com/kasak-jajodia/yubi-High-Precision-Bond-Pricing-Engiene` |
| **Branch** | `main` |
| **Author** | `Kasak Jajodia <kasakjajodia@gmail.com>` |
| **Verified Engine & Workbench Commit SHA** | `5f0ddf3d7c0687e33a75d04f53d7e6394c74a64a` |
| **Verification** | `pytest -v` (21/21 passing) & `python -m bond_engine.cli` (7,719 bonds/sec) |

---

## 2. Deliverables Checklist

| Requirement | Implementation | Verification |
|---|---|---|
| 50-digit `Decimal` core valuation | `src/bond_engine/conventions.py`, `src/bond_engine/pricing.py` | Existing 8 invariant tests + 10 new invariant tests + 3 web integration tests pass (`21 passed`) |
| Schedule caching & >5,000 bonds/sec | `@lru_cache(maxsize=4096)` + $O(1)$ geometric series PV + `price_portfolio` | Verified `7,672 bonds/sec` (loop) & `7,719 bonds/sec` (`price_portfolio`) |
| Quantitative risk suite | DV01, Macaulay Duration, Spread-to-Benchmark, Z-Spread solver, Key-Rate Durations, Scenario Shock Matrix (`-100` to `+100 bps`) | Verified mathematically in `tests/test_invariants.py` |
| Batch CSV/JSON I/O | `src/bond_engine/io.py` + `cli.py` `--batch-csv` / `--out-csv` / `--out-json` | Roundtrip CSV/JSON serialization verified |
| Dark-mode Institutional Web UI | `web/app.py` (FastAPI) + `web/index.html` (Tailwind + Chart.js) | Verified live HTTP 200 on `/`, `/health`, `/api/presets`, `/api/price`, `/api/batch/text`, `/api/batch/upload` |
| Dual-Path Reproducibility | `Dockerfile` + `pyproject.toml` + `README.md` (Docker + Zero-Docker local `.venv`) | Verified locally in `.venv` |

---

## 3. Sample Valuation Output (`settlement = 2026-12-06`, `ytm = 6.85%`)

| ISIN | Day Count | Clean Price | Dirty Price | Accrued Interest | MacDur | ModDur | Convexity | DV01 | Elasticity |
|---|---|---|---|---|---|---|---|---|---|
| `IN0020230085` | `30/360` | `1017.330924` | `1039.668702` | `22.337778` | `5.325577` | `5.149217` | `33.209405` | `0.535348` | `-0.352721` |
| `US912828ZT04` | `ACT/ACT` | `84.700642` | `84.947189` | `0.246547` | `6.395543` | `6.183751` | `45.272506` | `0.052529` | `-0.423587` |
| `IN0020250011` | `ACT/365` | `929.964290` | `929.964290` | `0.000000` | `1.095890` | `1.025634` | `2.011809` | `0.095380` | `-0.070256` |

---

## 4. Architectural & Mathematical Highlights

1. **Exact Parity Preservation:** Upgrading `dirty_price_from_ytm` to $O(1)$ closed-form geometric series preserves all 6 quantized decimal places identically to the original iterative loop while cutting 5,000-bond runtime from `6.2288s` to `0.6517s`.
2. **Shock & Convexity Asymmetry:** For `IN0020230085` at `6.85%` YTM, a `-100 bps` shock increases dirty price by `+55.303130` (`1094.971832`), whereas a `+100 bps` shock decreases dirty price by `-51.848858` (`987.819845`), reflecting positive convexity (`33.209405`).
3. **Z-Spread & Key-Rate Durations:** On a flat benchmark curve, `solve_z_spread` reproduces `bond_ytm - benchmark_ytm` to within `1e-6`, and linear tent-weighted Key-Rate Durations sum to `modified_duration` within `0.001`.

---

## 5. Key Debugging & Engineering Challenges Tackled

1. **Eliminating the 50-Digit `Decimal.__pow__` Throughput Bottleneck (9.6x Speedup with Exact Parity):**
   - *Symptom:* Initial profiling showed `5,000` valuations taking `6.2288s` (`803 bonds/sec`)—well below the `5,000+ bonds/sec` target.
   - *Root Cause:* Each `price_bond` call triggered `generate_schedule` and `accrued_interest` repeatedly across central finite-difference bumps (`ytm`, `ytm + dy`, `ytm - dy`), and `dirty_price_from_ytm` computed fractional powers `(1 + r) ** (w + k)` inside a per-coupon loop using 50-digit `Decimal` `ln()`/`exp()` operations.
   - *Fix & Edge-Case Handling:* Cached immutable `tuple[date, ...]` schedules and `_settlement_context` via `@lru_cache(maxsize=4096)`, and replaced the per-coupon fractional-power loop with an $O(1)$ closed-form geometric annuity & weighted-duration formulation requiring only one fractional power (`(1 + r) ** w`) per evaluation. Added explicit boundary guards for single-remaining-coupon (`n == 1`) and zero-yield (`r == 0`) cases so division-by-zero or negative-index exponents cannot occur. Verified bit-for-bit 6-decimal parity against all baseline prices while scaling throughput to `7,672 bonds/sec` (single loop) and `7,719 bonds/sec` (`price_portfolio`).

2. **Cross-Environment Containerization & Non-Interactive Server Probing:**
   - *Symptom:* `docker info` hung on Windows due to disabled firmware virtualization (`WSL2 is unable to start`), and automated PowerShell `Invoke-WebRequest` probes threw `ReadConsoleOutput` (`0x5`) in headless shells.
   - *Fix:* Verified the full HTTP/REST surface via `httpx` against live `uvicorn` (`200 OK` on `/` and `/health`) and documented a Dual-Path Quickstart (standard `Dockerfile` + Zero-Docker local `.venv` with pinned `pyproject.toml` dependencies).

---

## 6. AI Assistance Audit Log

In accordance with challenge transparency guidelines, below is the complete log of AI assistance used during engineering and verification:

| Phase | Scope & Tooling | Human Review & Verification |
|---|---|---|
| **Baseline Inspection** | Analyzed existing `conventions.py`, `pricing.py`, `cli.py`, `test_invariants.py`, `Dockerfile` | Confirmed baseline 8/8 tests pass and `803 bonds/sec` baseline throughput. |
| **Performance & Quantitative Engine** | Designed `@lru_cache` schedule/context caching, $O(1)$ closed-form PV/Macaulay duration, DV01, Z-Spread solver, KRD tent profile, `-100..+100 bps` shock matrix, and `price_portfolio` + CSV/JSON I/O | Verified exact numeric parity against original baseline outputs to all 6 decimal places and benchmarked `7,672–7,719 bonds/sec`. |
| **Invariant Test Expansion** | Authored 10 additional invariant tests covering DV01, Macaulay vs Modified duration, shock convexity asymmetry, portfolio parity, Z-spread flat-curve roundtrip, KRD sum rule, and CSV/JSON I/O + 3 web API tests | Executed `pytest -v`; all 21/21 tests passed. |
| **Web Workbench & Visuals** | Built `web/app.py` (FastAPI), `web/index.html` (Tailwind + Chart.js dark-mode UI), and `assets/banner.svg` + Mermaid architecture diagram | Verified live server startup, HTTP 200 responses, and end-to-end JSON/CSV API payloads. |
| **Reproducibility & Docs** | Authored `pyproject.toml`, updated `Dockerfile`, `.gitignore`, `README.md`, and `SUBMISSION.md` | Verified clean `.venv` install, tests, CLI, Web UI, and Git history. |
