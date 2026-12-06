<div align="center">

![Yubi High-Precision Bond Pricing Engine](assets/banner.svg)

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](pyproject.toml)
[![Decimal Precision](https://img.shields.io/badge/Decimal_Context-50_Digits-06B6D4?style=for-the-badge)](src/bond_engine/conventions.py)
[![Tests](https://img.shields.io/badge/Tests-21%2F21_Passing-10B981?style=for-the-badge)](tests/test_invariants.py)
[![FastAPI Workbench](https://img.shields.io/badge/Web_UI-FastAPI_%2B_Chart.js-009688?style=for-the-badge&logo=fastapi&logoColor=white)](web/app.py)
[![Docker Ready](https://img.shields.io/badge/Docker-Ready-2496ED?style=for-the-badge&logo=docker&logoColor=white)](Dockerfile)

</div>

**Candidate:** Kasak Jajodia (`23BCG10018`) — Vellore Institute of Technology  
**Submission Track:** Yubi Coding Challenge — Problem 1: Institutional Fixed-Income Pricing & Risk Engine

A deterministic, IEEE-754-free fixed-income valuation, yield-solving, and portfolio risk analytics engine implemented in Python with a **50-digit `decimal.Decimal` arithmetic context**, paired with an interactive dark-mode FastAPI + Chart.js institutional pricing workbench.

---

## 1. System Architecture & Data Flow

```mermaid
flowchart LR
    A["BondSpec (Frozen) + Settlement Date"] --> B["LRU-Cached Schedule & Context<br/>(@lru_cache maxsize=4096)"]
    B --> C{"Solve Mode"}
    C -->|"Target YTM"| D["O(1) Geometric Series PV<br/>(50-Digit Decimal)"]
    C -->|"Target Clean Price"| E["Hybrid Newton-Raphson<br/>+ Bisection Solver (tol 1e-12)"]
    E --> D
    D --> F["Risk & Spread Suite<br/>MacDur · ModDur · Convexity · DV01<br/>Z-Spread · KRD · Shocks (-100..+100 bps)"]
    F --> G["Batch CLI & CSV/JSON I/O<br/>(price_portfolio: 7,719 bonds/sec)"]
    F --> H["FastAPI + Chart.js Workbench<br/>(Convexity Curve · KRD · Batch UI)"]
```

### Repository Layout

```text
├── assets/
│   └── banner.svg                  # Animated institutional price-vs-yield header visual
├── pyproject.toml                  # Pinned runtime & dev dependencies (Python >=3.11)
├── Dockerfile                      # Reproducible container for tests, CLI, and Web UI
├── src/bond_engine/
│   ├── __init__.py                 # Public package exports
│   ├── conventions.py              # 50-digit Decimal context, DayCountConvention, BondSpec, LRU-cached schedules
│   ├── pricing.py                  # O(1) valuation, hybrid YTM/Z-Spread solvers, DV01, MacDur, ModDur, Convexity, KRD, Shocks, Batch Portfolio
│   ├── io.py                       # Exact-Decimal CSV & JSON batch portfolio import/export
│   └── cli.py                      # Benchmark runner & batch CSV/JSON valuation CLI
├── web/
│   ├── app.py                      # FastAPI REST API + workbench host
│   └── index.html                  # Dark-mode institutional pricing dashboard (Tailwind + Chart.js)
└── tests/
    ├── test_invariants.py          # Mathematical, numerical, and portfolio parity invariants (18 tests)
    └── test_web.py                 # FastAPI endpoint & batch upload/pricing integration tests (3 tests)
```

---

## 2. Numerical Precision & Solver Guarantees

### 2.1 Why 50-Digit `Decimal` Arithmetic?
Standard 64-bit IEEE-754 floating-point (`float`) provides only ~15–17 significant digits and cannot represent base-10 fractional coupon rates (e.g., `0.0718`), basis-point shocks (`0.0001`), or accrued fractions without binary rounding drift. Across multi-million-notional portfolios or second-order finite differences (where convexity divides by $\Delta y^2 = 10^{-8}$), `float64` cancellation errors corrupt sub-paise/sub-cent digits.

All core arithmetic in `bond_engine` executes under `decimal.getcontext().prec = 50` with `ROUND_HALF_UP` quantization applied only at the final reporting boundary (`1e-6` for prices/risks, `1e-8` for yields/spreads).

### 2.2 Hybrid Newton-Raphson + Bisection Root-Finding
Both `solve_ytm` and `solve_z_spread` guarantee convergence to `tol = 1e-12`:
1. **Stage 1 (Newton-Raphson):** Starts from an informed seed (`coupon_rate` for YTM, `0` for Z-spread) using finite-difference slope $\Delta f / \epsilon$ ($\epsilon = 10^{-7}$) inside strict domain bounds `(-0.50, 2.00)`. Typically converges in 4–6 iterations.
2. **Stage 2 (Guaranteed Bisection Fallback):** If Newton steps exit bounds or encounter near-zero derivative (e.g., extreme distressed prices or deep negative yields), execution seamlessly falls back to bracketed bisection over up to 200 iterations, guaranteeing monotonic bracket contraction without divergence.

### 2.3 Quantitative Analytics Supported
- **Clean Price, Dirty Price, Accrued Interest** across `30/360`, `ACT/360`, `ACT/365`, and `ACT/ACT`.
- **Macaulay Duration & Modified Duration** (verified $\text{MacDur} \ge \text{ModDur}$ for positive yields).
- **DV01 (Dollar Value of an 01)** via central 1 bp shock: $\frac{P(y - 1\text{bp}) - P(y + 1\text{bp})}{2}$.
- **Convexity & Price Elasticity**: exact second-order central finite-difference convexity and yield elasticity.
- **Spread-to-Benchmark & Z-Spread Solver**: solves constant spread over a piecewise-linear zero-coupon spot curve.
- **Scenario Yield-Shock Matrix (`-100 bps` to `+100 bps`)**: full repricing vs. 2nd-order Duration+Convexity Taylor approximation.
- **Key-Rate Duration (KRD) Profile**: linear tent-function curve shocks across standard 1Y–30Y tenor buckets.
- **Batch Portfolio Valuation (`price_portfolio`) & CSV/JSON I/O**: 1-to-1 parity with single-bond valuation plus dirty-value-weighted portfolio aggregates.

---

## 3. Performance Optimization & Benchmarks

- **Immutable Schedule Caching:** `generate_schedule(bond)` and `_settlement_context(bond, settlement)` use `@lru_cache(maxsize=4096)` keyed on frozen `BondSpec` and `date` instances.
- **$O(1)$ Closed-Form Cashflow Discounting:** Coupon bond present value and Macaulay duration are evaluated via exact geometric annuity summation instead of per-coupon fractional `Decimal.__pow__` loops, reducing fractional power evaluations from $O(N)$ to $1$ per price evaluation.

| Benchmark Mode | Sample Size | Elapsed Time | Throughput |
|---|---|---|---|
| Baseline (pre-optimization) | `5,000` bonds | `6.2288s` | `803 bonds/sec` |
| Upgraded single-bond loop | `5,000` bonds | `0.6517s` | **`7,672 bonds/sec`** |
| Upgraded batch `price_portfolio` | `5,000` bonds | `0.6478s` | **`7,719 bonds/sec`** |

---

## 4. Dual-Path Quickstart

### Path A: Standard Docker Build & Run

Build the container image:
```bash
docker build -t yubi-bond-engine:latest .
```

Run the full invariant test suite + CLI performance benchmark:
```bash
docker run --rm yubi-bond-engine:latest
```

Launch the Interactive Institutional Web UI on `http://localhost:8000`:
```bash
docker run --rm -p 8000:8000 yubi-bond-engine:latest \
  uvicorn web.app:app --host 0.0.0.0 --port 8000
```

---

### Path B: Zero-Docker Local Reproducibility Alternative

For environments without Docker Desktop or WSL2 virtualization, all components run natively using **Python `>=3.11`** and a local virtual environment with pinned dependencies from `pyproject.toml`:

**1. Create and activate the virtual environment:**

Windows (PowerShell):
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Linux / macOS:
```bash
python3 -m venv .venv
source .venv/bin/activate
```

**2. Install pinned dependencies:**
```bash
pip install -e ".[dev]"
```
*(Or directly: `pip install fastapi==0.115.6 uvicorn==0.34.0 python-multipart==0.0.20 httpx==0.28.1 pytest==8.3.4`)*

**3. Run tests & CLI benchmark:**

Windows (PowerShell):
```powershell
$env:PYTHONPATH = "src;."
python -m pytest -v
python -m bond_engine.cli
```

Linux / macOS:
```bash
PYTHONPATH=src:. python -m pytest -v
PYTHONPATH=src:. python -m bond_engine.cli
```

**4. Run Batch CSV Valuation from CLI:**
```bash
PYTHONPATH=src python -m bond_engine.cli --batch-csv portfolio.csv --out-csv results.csv --out-json results.json
```

**5. Launch the Interactive Web Workbench:**
```bash
PYTHONPATH=src:. uvicorn web.app:app --host 127.0.0.1 --port 8000
```
Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser.
