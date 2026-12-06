from datetime import date
from decimal import Decimal
import json
import pytest

from bond_engine.conventions import BondSpec, DayCountConvention, generate_schedule
from bond_engine.io import (
    export_results_csv,
    export_results_json,
    load_portfolio_csv,
    load_portfolio_json,
)
from bond_engine.pricing import (
    PortfolioBondInput,
    dirty_price_from_ytm,
    key_rate_durations,
    price_bond,
    price_portfolio,
    scenario_yield_shock_matrix,
    solve_z_spread,
    spread_to_benchmark,
)


@pytest.mark.parametrize("conv", list(DayCountConvention))
def test_dirty_clean_accrued_parity_invariant(conv):
    bond = BondSpec("TEST00000001", Decimal("1000"), Decimal("0.08"), 2, date(2024, 1, 15), date(2030, 1, 15), conv)
    res = price_bond(bond, date(2026, 4, 20), ytm=Decimal("0.0725"))
    assert abs((res.clean_price + res.accrued_interest) - res.dirty_price) <= Decimal("0.000002")


def test_ytm_roundtrip_inversion_invariant():
    bond = BondSpec("TEST00000002", Decimal("100"), Decimal("0.065"), 2, date(2023, 6, 1), date(2029, 6, 1), DayCountConvention.ACT_ACT)
    target_ytm = Decimal("0.07891234")
    priced = price_bond(bond, date(2026, 9, 10), ytm=target_ytm)
    inverted = price_bond(bond, date(2026, 9, 10), clean_price=priced.clean_price)
    assert abs(inverted.ytm - target_ytm) < Decimal("0.000001")


def test_price_yield_monotonicity_and_positive_convexity():
    bond = BondSpec("TEST00000003", Decimal("1000"), Decimal("0.07"), 4, date(2022, 3, 1), date(2032, 3, 1), DayCountConvention.THIRTY_360)
    settlement = date(2026, 12, 6)
    p_low_y = dirty_price_from_ytm(bond, settlement, Decimal("0.04"))
    p_mid_y = dirty_price_from_ytm(bond, settlement, Decimal("0.07"))
    p_high_y = dirty_price_from_ytm(bond, settlement, Decimal("0.11"))
    assert p_low_y > p_mid_y > p_high_y
    res = price_bond(bond, settlement, ytm=Decimal("0.07"))
    assert res.modified_duration > Decimal("0")
    assert res.convexity > Decimal("0")
    assert res.price_elasticity < Decimal("0")


def test_zero_coupon_and_negative_yield_edge_cases():
    zcb = BondSpec("TESTZCB00001", Decimal("1000"), Decimal("0.00"), 0, date(2025, 1, 1), date(2028, 1, 1), DayCountConvention.ACT_365)
    res_neg = price_bond(zcb, date(2026, 1, 1), ytm=Decimal("-0.015"))
    assert res_neg.accrued_interest == Decimal("0")
    assert res_neg.dirty_price == res_neg.clean_price > Decimal("1000")


def test_coupon_date_zero_accrued_invariant():
    bond = BondSpec("TESTCPN00001", Decimal("1000"), Decimal("0.08"), 2, date(2024, 6, 15), date(2029, 6, 15), DayCountConvention.ACT_ACT)
    res = price_bond(bond, date(2026, 6, 15), ytm=Decimal("0.08"))
    assert res.accrued_interest == Decimal("0")
    assert abs(res.clean_price - Decimal("1000")) < Decimal("0.0001")


def test_dv01_definition_and_duration_consistency():
    bond = BondSpec("IN0020230085", Decimal("1000"), Decimal("0.0718"), 2, date(2023, 8, 14), date(2033, 8, 14), DayCountConvention.THIRTY_360)
    settlement = date(2026, 12, 6)
    ytm = Decimal("0.0685")
    res = price_bond(bond, settlement, ytm=ytm)
    p_up = dirty_price_from_ytm(bond, settlement, ytm + Decimal("0.0001"))
    p_down = dirty_price_from_ytm(bond, settlement, ytm - Decimal("0.0001"))
    expected_dv01 = (p_down - p_up) / Decimal("2")
    assert res.dv01 > Decimal("0")
    assert abs(res.dv01 - expected_dv01) <= Decimal("0.000001")
    assert abs(res.dv01 - (res.modified_duration * res.dirty_price * Decimal("0.0001"))) <= Decimal("0.000002")


@pytest.mark.parametrize("conv", list(DayCountConvention))
def test_macaulay_ge_modified_duration_positive_yield(conv):
    coupon_bond = BondSpec("TESTDUR00001", Decimal("1000"), Decimal("0.075"), 2, date(2024, 2, 1), date(2031, 2, 1), conv)
    zcb = BondSpec("TESTDUR00002", Decimal("1000"), Decimal("0.00"), 0, date(2025, 1, 1), date(2030, 1, 1), conv)
    settlement = date(2026, 12, 6)
    ytm = Decimal("0.065")

    res_cpn = price_bond(coupon_bond, settlement, ytm=ytm)
    assert res_cpn.macaulay_duration >= res_cpn.modified_duration > Decimal("0")
    expected_cpn_mac = res_cpn.modified_duration * (Decimal("1") + ytm / Decimal("2"))
    assert abs(res_cpn.macaulay_duration - expected_cpn_mac) < Decimal("0.00001")

    res_zcb = price_bond(zcb, settlement, ytm=ytm)
    assert res_zcb.macaulay_duration >= res_zcb.modified_duration > Decimal("0")
    expected_zcb_mac = res_zcb.modified_duration * (Decimal("1") + ytm)
    assert abs(res_zcb.macaulay_duration - expected_zcb_mac) < Decimal("0.00001")


def test_scenario_yield_shock_symmetry_and_convexity():
    bond = BondSpec("US912828ZT04", Decimal("100"), Decimal("0.0425"), 2, date(2024, 5, 15), date(2034, 5, 15), DayCountConvention.ACT_ACT)
    settlement = date(2026, 12, 6)
    matrix = scenario_yield_shock_matrix(bond, settlement, Decimal("0.055"))
    by_shock = {row.shock_bps: row for row in matrix}

    assert by_shock[0].price_change == Decimal("0.000000")
    for mag in (10, 25, 50, 75, 100):
        gain = by_shock[-mag].price_change
        loss = by_shock[mag].price_change
        assert gain > Decimal("0")
        assert loss < Decimal("0")
        # Positive convexity guarantees price gain on -shock exceeds magnitude of loss on +shock
        assert gain > abs(loss)
        # Duration + convexity Taylor approximation stays tight within a few cents
        assert abs(by_shock[mag].duration_convexity_approx - loss) < Decimal("0.01")


def test_batch_portfolio_parity_and_aggregation():
    settlement = date(2026, 12, 6)
    b1 = BondSpec("IN0020230085", Decimal("1000"), Decimal("0.0718"), 2, date(2023, 8, 14), date(2033, 8, 14), DayCountConvention.THIRTY_360)
    b2 = BondSpec("US912828ZT04", Decimal("100"), Decimal("0.0425"), 2, date(2024, 5, 15), date(2034, 5, 15), DayCountConvention.ACT_ACT)
    b3 = BondSpec("IN0020250011", Decimal("1000"), Decimal("0.0000"), 0, date(2025, 1, 10), date(2028, 1, 10), DayCountConvention.ACT_365)

    r1 = price_bond(b1, settlement, ytm=Decimal("0.0685"))
    r2 = price_bond(b2, settlement, clean_price=Decimal("84.700642"))
    r3 = price_bond(b3, settlement, ytm=Decimal("0.0685"))

    batch = [
        PortfolioBondInput(b1, settlement, ytm=Decimal("0.0685"), notional_units=Decimal("2")),
        PortfolioBondInput(b2, settlement, clean_price=Decimal("84.700642"), notional_units=Decimal("10")),
        PortfolioBondInput(b3, settlement, ytm=Decimal("0.0685"), notional_units=Decimal("1")),
    ]
    port = price_portfolio(batch)
    assert port.count == 3
    assert port.results == (r1, r2, r3)

    expected_dirty = r1.dirty_price * 2 + r2.dirty_price * 10 + r3.dirty_price
    expected_dv01 = r1.dv01 * 2 + r2.dv01 * 10 + r3.dv01
    assert port.total_dirty_value == expected_dirty
    assert port.total_dv01 == expected_dv01


def test_spread_to_benchmark_and_z_spread_roundtrip():
    bond = BondSpec("IN0020230085", Decimal("1000"), Decimal("0.0718"), 2, date(2023, 8, 14), date(2033, 8, 14), DayCountConvention.THIRTY_360)
    settlement = date(2026, 12, 6)
    target_ytm = Decimal("0.0735")
    benchmark_ytm = Decimal("0.0650")
    res = price_bond(bond, settlement, ytm=target_ytm)

    spr = spread_to_benchmark(bond, settlement, res.clean_price, benchmark_ytm)
    assert abs(spr.spread - Decimal("0.0085")) < Decimal("0.000001")
    assert abs(spr.spread_bps - Decimal("85")) < Decimal("0.01")

    # On a flat spot curve at benchmark_ytm, Z-spread must equal bond_ytm - benchmark_ytm
    flat_curve = [(Decimal("1"), benchmark_ytm), (Decimal("5"), benchmark_ytm), (Decimal("10"), benchmark_ytm)]
    z_flat = solve_z_spread(bond, settlement, res.clean_price, flat_curve)
    assert abs(z_flat - Decimal("0.0085")) < Decimal("0.000001")


def test_key_rate_durations_sum_to_modified_duration():
    bond = BondSpec("IN0020230085", Decimal("1000"), Decimal("0.0718"), 2, date(2023, 8, 14), date(2033, 8, 14), DayCountConvention.THIRTY_360)
    settlement = date(2026, 12, 6)
    ytm = Decimal("0.0685")
    res = price_bond(bond, settlement, ytm=ytm)
    krds = key_rate_durations(bond, settlement, ytm)
    total_krd = sum(row.krd for row in krds)
    assert abs(total_krd - res.modified_duration) < Decimal("0.001")


def test_csv_and_json_batch_io_and_schedule_cache():
    csv_text = (
        "isin,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count,settlement_date,ytm,clean_price,notional_units\n"
        "IN0020230085,1000,0.0718,2,2023-08-14,2033-08-14,30/360,2026-12-06,0.0685,,1\n"
        "US912828ZT04,100,0.0425,2,2024-05-15,2034-05-15,ACT/ACT,2026-12-06,,84.700642,5\n"
    )
    items = load_portfolio_csv(csv_text)
    port = price_portfolio(items)
    out_csv = export_results_csv(port)
    out_json = export_results_json(port)

    assert "IN0020230085" in out_csv
    assert "US912828ZT04" in out_csv
    parsed_json = json.loads(out_json)
    assert parsed_json["summary"]["count"] == 2
    assert len(parsed_json["results"]) == 2

    json_input = json.dumps(
        [
            {
                "isin": "IN0020250011",
                "face_value": "1000",
                "coupon_rate": "0.00",
                "frequency": 0,
                "issue_date": "2025-01-10",
                "maturity_date": "2028-01-10",
                "day_count": "ACT/365",
                "settlement_date": "2026-12-06",
                "ytm": "0.0685",
            }
        ]
    )
    json_items = load_portfolio_json(json_input)
    assert len(json_items) == 1

    generate_schedule.cache_clear()
    generate_schedule(items[0].bond)
    generate_schedule(items[0].bond)
    assert generate_schedule.cache_info().hits >= 1
