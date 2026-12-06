from __future__ import annotations
import argparse
from datetime import date
from decimal import Decimal
from pathlib import Path
import time

from bond_engine.conventions import BondSpec, DayCountConvention
from bond_engine.io import export_results_csv, export_results_json, load_portfolio_csv
from bond_engine.pricing import (
    PortfolioBondInput,
    price_bond,
    price_portfolio,
    scenario_yield_shock_matrix,
    solve_z_spread,
)


def run_benchmark(n: int = 5000) -> None:
    sample_bonds = [
        BondSpec("IN0020230085", Decimal("1000"), Decimal("0.0718"), 2, date(2023, 8, 14), date(2033, 8, 14), DayCountConvention.THIRTY_360),
        BondSpec("US912828ZT04", Decimal("100"), Decimal("0.0425"), 2, date(2024, 5, 15), date(2034, 5, 15), DayCountConvention.ACT_ACT),
        BondSpec("IN0020250011", Decimal("1000"), Decimal("0.0000"), 0, date(2025, 1, 10), date(2028, 1, 10), DayCountConvention.ACT_365),
    ]
    settlement = date(2026, 12, 6)

    print("=== Yubi High-Precision Bond Pricing Engine ===")
    for b in sample_bonds:
        res = price_bond(b, settlement, ytm=Decimal("0.0685"))
        print(
            f"{res.isin} | Clean: {res.clean_price} | Dirty: {res.dirty_price} | "
            f"AI: {res.accrued_interest} | MacDur: {res.macaulay_duration} | "
            f"ModDur: {res.modified_duration} | Conv: {res.convexity} | "
            f"DV01: {res.dv01} | Elast: {res.price_elasticity}"
        )

    # Sample Z-spread and Shock Matrix summary on IN0020230085
    in_gsec = sample_bonds[0]
    in_res = price_bond(in_gsec, settlement, ytm=Decimal("0.0685"))
    spot_curve = [
        (Decimal("1"), Decimal("0.0610")),
        (Decimal("3"), Decimal("0.0630")),
        (Decimal("5"), Decimal("0.0645")),
        (Decimal("10"), Decimal("0.0660")),
    ]
    z_spr = solve_z_spread(in_gsec, settlement, in_res.clean_price, spot_curve)
    shocks = scenario_yield_shock_matrix(in_gsec, settlement, Decimal("0.0685"), shocks_bps=(-100, 0, 100))
    print(
        f"\nAnalytics ({in_gsec.isin}): Z-Spread = {z_spr * Decimal('10000'):.2f} bps | "
        f"-100bps Dirty = {shocks[0].dirty_price} ({shocks[0].price_change:+}) | "
        f"+100bps Dirty = {shocks[2].dirty_price} ({shocks[2].price_change:+})"
    )

    # Single-bond loop benchmark
    t0 = time.perf_counter()
    for i in range(n):
        b = sample_bonds[i % len(sample_bonds)]
        price_bond(b, settlement, ytm=Decimal("0.0650") + Decimal(i % 50) * Decimal("0.0001"))
    elapsed = time.perf_counter() - t0
    print(f"\nBenchmark (single loop): Priced {n} bonds in {elapsed:.4f}s ({n / elapsed:,.0f} bonds/sec)")

    # Batch portfolio benchmark
    batch = [
        PortfolioBondInput(
            bond=sample_bonds[i % len(sample_bonds)],
            settlement=settlement,
            ytm=Decimal("0.0650") + Decimal(i % 50) * Decimal("0.0001"),
        )
        for i in range(n)
    ]
    t1 = time.perf_counter()
    port_res = price_portfolio(batch)
    elapsed_batch = time.perf_counter() - t1
    print(
        f"Benchmark (price_portfolio): Priced {port_res.count} bonds in {elapsed_batch:.4f}s "
        f"({port_res.count / elapsed_batch:,.0f} bonds/sec) | Total DV01: {port_res.total_dv01}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Yubi High-Precision Bond Pricing Engine CLI")
    parser.add_argument("--batch-csv", type=Path, default=None, help="Path to input portfolio CSV file")
    parser.add_argument("--out-csv", type=Path, default=None, help="Path to write valuation results CSV")
    parser.add_argument("--out-json", type=Path, default=None, help="Path to write valuation results JSON")
    parser.add_argument("--count", type=int, default=5000, help="Number of bonds for benchmark mode")
    args = parser.parse_args()

    if args.batch_csv is not None:
        items = load_portfolio_csv(args.batch_csv)
        portfolio = price_portfolio(items)
        if args.out_csv is not None:
            export_results_csv(portfolio, args.out_csv)
        if args.out_json is not None:
            export_results_json(portfolio, args.out_json)
        print(
            f"Priced {portfolio.count} bonds | Total Clean: {portfolio.total_clean_value} | "
            f"Total Dirty: {portfolio.total_dirty_value} | Total DV01: {portfolio.total_dv01} | "
            f"Wtd YTM: {portfolio.weighted_ytm} | Wtd ModDur: {portfolio.weighted_modified_duration}"
        )
        return

    run_benchmark(n=args.count)


if __name__ == "__main__":
    main()
