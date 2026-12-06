from __future__ import annotations
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from typing import Iterable, Sequence

from bond_engine.conventions import BondSpec, generate_schedule, year_fraction

_ZERO = Decimal("0")
_ONE = Decimal("1")
_TWO = Decimal("2")
_HALF = Decimal("0.5")
_HUNDRED = Decimal("100")
_BPS_DIVISOR = Decimal("10000")
_DY = Decimal("0.0001")
_Q6 = Decimal("0.000001")
_Q8 = Decimal("0.00000001")


@dataclass(frozen=True)
class ValuationResult:
    isin: str
    clean_price: Decimal
    dirty_price: Decimal
    accrued_interest: Decimal
    ytm: Decimal
    macaulay_duration: Decimal
    modified_duration: Decimal
    convexity: Decimal
    dv01: Decimal
    price_elasticity: Decimal


@dataclass(frozen=True)
class PortfolioBondInput:
    bond: BondSpec
    settlement: date
    ytm: Decimal | None = None
    clean_price: Decimal | None = None
    notional_units: Decimal = _ONE


@dataclass(frozen=True)
class PortfolioValuationResult:
    results: tuple[ValuationResult, ...]
    count: int
    total_clean_value: Decimal
    total_dirty_value: Decimal
    total_accrued_interest: Decimal
    total_dv01: Decimal
    weighted_ytm: Decimal
    weighted_macaulay_duration: Decimal
    weighted_modified_duration: Decimal
    weighted_convexity: Decimal


@dataclass(frozen=True)
class ScenarioShockRow:
    shock_bps: int
    shocked_ytm: Decimal
    clean_price: Decimal
    dirty_price: Decimal
    price_change: Decimal
    pct_change: Decimal
    duration_convexity_approx: Decimal
    macaulay_duration: Decimal
    modified_duration: Decimal
    convexity: Decimal
    dv01: Decimal


@dataclass(frozen=True)
class KeyRateDurationRow:
    tenor_years: Decimal
    krd: Decimal
    kr_dv01: Decimal


@dataclass(frozen=True)
class CashFlowRow:
    period: int
    payment_date: date
    years_to_payment: Decimal
    coupon: Decimal
    principal: Decimal
    total_cashflow: Decimal
    discount_factor: Decimal
    present_value: Decimal


@dataclass(frozen=True)
class SpreadResult:
    isin: str
    bond_ytm: Decimal
    benchmark_ytm: Decimal
    spread: Decimal
    spread_bps: Decimal


@dataclass(frozen=True)
class _SettlementContext:
    bond: BondSpec
    settlement: date
    is_zero_coupon: bool
    accrued_interest: Decimal
    prev_cpn: date
    next_cpn: date
    t_zcb: Decimal
    w: Decimal
    n_future: int
    future_dates: tuple[date, ...]
    period_coupon: Decimal
    freq_dec: Decimal


@lru_cache(maxsize=4096)
def _settlement_context(bond: BondSpec, settlement: date) -> _SettlementContext:
    if settlement < bond.issue_date or settlement >= bond.maturity_date:
        raise ValueError("settlement must satisfy issue_date <= settlement < maturity_date")

    if bond.frequency == 0 or bond.coupon_rate == _ZERO:
        t_zcb = year_fraction(settlement, bond.maturity_date, bond.day_count)
        return _SettlementContext(
            bond=bond,
            settlement=settlement,
            is_zero_coupon=True,
            accrued_interest=_ZERO,
            prev_cpn=bond.issue_date,
            next_cpn=bond.maturity_date,
            t_zcb=t_zcb,
            w=_ZERO,
            n_future=1,
            future_dates=(bond.maturity_date,),
            period_coupon=_ZERO,
            freq_dec=_ONE,
        )

    schedule = generate_schedule(bond)
    next_idx = bisect_right(schedule, settlement)
    next_cpn = schedule[next_idx]
    prev_cpn = schedule[next_idx - 1] if next_idx > 0 else bond.issue_date
    future_dates = schedule[next_idx:]

    freq_dec = Decimal(bond.frequency)
    period_coupon = bond.face_value * bond.coupon_rate / freq_dec
    full_frac = year_fraction(prev_cpn, next_cpn, bond.day_count, next_cpn, bond.frequency)
    accr_frac = year_fraction(prev_cpn, settlement, bond.day_count, next_cpn, bond.frequency)
    ai = _ZERO if full_frac == _ZERO else period_coupon * (accr_frac / full_frac)

    rem_period = year_fraction(settlement, next_cpn, bond.day_count, next_cpn, bond.frequency)
    w = (rem_period / full_frac) if full_frac > _ZERO else _ONE

    return _SettlementContext(
        bond=bond,
        settlement=settlement,
        is_zero_coupon=False,
        accrued_interest=ai,
        prev_cpn=prev_cpn,
        next_cpn=next_cpn,
        t_zcb=_ZERO,
        w=w,
        n_future=len(future_dates),
        future_dates=future_dates,
        period_coupon=period_coupon,
        freq_dec=freq_dec,
    )


def _pv_and_mac_dur(ctx: _SettlementContext, ytm: Decimal, with_mac_dur: bool = False) -> tuple[Decimal, Decimal]:
    if ytm <= -_ONE:
        raise ValueError("YTM cannot be <= -100%")

    if ctx.is_zero_coupon:
        pv = ctx.bond.face_value / ((_ONE + ytm) ** ctx.t_zcb)
        return pv, ctx.t_zcb

    period_rate = ytm / ctx.freq_dec
    if period_rate <= -_ONE:
        raise ValueError("Periodic yield cannot be <= -100%")

    n = ctx.n_future
    w = ctx.w
    c = ctx.period_coupon
    f = ctx.bond.face_value

    if period_rate == _ZERO:
        pv = c * Decimal(n) + f
        if not with_mac_dur:
            return pv, _ZERO
        weighted = c * (Decimal(n) * w + Decimal(n * (n - 1) // 2)) + f * (w + Decimal(n - 1))
        mac_dur = weighted / (pv * ctx.freq_dec)
        return pv, mac_dur

    one_plus_r = _ONE + period_rate
    if n == 1:
        pv_at_next = c + f
        pv = pv_at_next / (one_plus_r ** w)
        mac_dur = (w / ctx.freq_dec) if with_mac_dur else _ZERO
        return pv, mac_dur

    pow_nm1 = one_plus_r ** (n - 1)
    inv_pow_nm1 = _ONE / pow_nm1
    annuity_at_next = (one_plus_r - inv_pow_nm1) / period_rate
    pv_at_next = c * annuity_at_next + f * inv_pow_nm1
    pv = pv_at_next / (one_plus_r ** w)

    if not with_mac_dur:
        return pv, _ZERO

    # Sum_{k=0}^{n-1} k / (1+r)^k = ((1+r) - n*(1+r)^{-(n-2)} + (n-1)*(1+r)^{-(n-1)}) / r^2
    inv_pow_nm2 = inv_pow_nm1 * one_plus_r
    k_sum = (one_plus_r - Decimal(n) * inv_pow_nm2 + Decimal(n - 1) * inv_pow_nm1) / (period_rate * period_rate)
    weighted_at_next = w * pv_at_next + c * k_sum + f * Decimal(n - 1) * inv_pow_nm1
    mac_dur = weighted_at_next / (pv_at_next * ctx.freq_dec)
    return pv, mac_dur


def accrued_interest(bond: BondSpec, settlement: date) -> tuple[Decimal, date, date]:
    ctx = _settlement_context(bond, settlement)
    return ctx.accrued_interest, ctx.prev_cpn, ctx.next_cpn


def dirty_price_from_ytm(bond: BondSpec, settlement: date, ytm: Decimal) -> Decimal:
    ctx = _settlement_context(bond, settlement)
    pv, _ = _pv_and_mac_dur(ctx, ytm, with_mac_dur=False)
    return pv


def _solve_ytm_ctx(ctx: _SettlementContext, clean_price: Decimal, tol: Decimal = Decimal("1e-12")) -> Decimal:
    target_dirty = clean_price + ctx.accrued_interest
    if target_dirty <= _ZERO:
        raise ValueError("Dirty price must be strictly positive")

    low = Decimal("-0.50")
    high = Decimal("2.00")
    y = ctx.bond.coupon_rate if ctx.bond.coupon_rate > _ZERO else Decimal("0.05")
    eps = Decimal("1e-7")

    for _ in range(100):
        f_y = _pv_and_mac_dur(ctx, y)[0] - target_dirty
        if abs(f_y) < tol:
            return y
        f_up = _pv_and_mac_dur(ctx, y + eps)[0] - target_dirty
        df = (f_up - f_y) / eps
        if df == _ZERO:
            break
        y_next = y - f_y / df
        if low < y_next < high:
            y = y_next
        else:
            break

    f_low = _pv_and_mac_dur(ctx, low)[0] - target_dirty
    for _ in range(200):
        mid = (low + high) / _TWO
        f_mid = _pv_and_mac_dur(ctx, mid)[0] - target_dirty
        if abs(f_mid) < tol or (high - low) / _TWO < tol:
            return mid
        if (f_low < _ZERO and f_mid < _ZERO) or (f_low > _ZERO and f_mid > _ZERO):
            low, f_low = mid, f_mid
        else:
            high = mid
    return (low + high) / _TWO


def solve_ytm(bond: BondSpec, settlement: date, clean_price: Decimal, tol: Decimal = Decimal("1e-12")) -> Decimal:
    ctx = _settlement_context(bond, settlement)
    return _solve_ytm_ctx(ctx, clean_price, tol=tol)


def price_bond(
    bond: BondSpec,
    settlement: date,
    ytm: Decimal | None = None,
    clean_price: Decimal | None = None,
) -> ValuationResult:
    if (ytm is None) == (clean_price is None):
        raise ValueError("Provide exactly one of ytm or clean_price")

    ctx = _settlement_context(bond, settlement)
    ai = ctx.accrued_interest
    if ytm is None:
        assert clean_price is not None
        resolved_ytm = _solve_ytm_ctx(ctx, clean_price)
        dirty, mac_dur = _pv_and_mac_dur(ctx, resolved_ytm, with_mac_dur=True)
        clean = clean_price
    else:
        resolved_ytm = ytm
        dirty, mac_dur = _pv_and_mac_dur(ctx, resolved_ytm, with_mac_dur=True)
        clean = dirty - ai

    p_up, _ = _pv_and_mac_dur(ctx, resolved_ytm + _DY)
    p_down, _ = _pv_and_mac_dur(ctx, resolved_ytm - _DY)

    dv01 = (p_down - p_up) / _TWO
    mod_dur = dv01 / (dirty * _DY)
    convexity = (p_up + p_down - _TWO * dirty) / (dirty * (_DY ** 2))
    elasticity = -mod_dur * resolved_ytm

    return ValuationResult(
        isin=bond.isin,
        clean_price=clean.quantize(_Q6, rounding=ROUND_HALF_UP),
        dirty_price=dirty.quantize(_Q6, rounding=ROUND_HALF_UP),
        accrued_interest=ai.quantize(_Q6, rounding=ROUND_HALF_UP),
        ytm=resolved_ytm.quantize(_Q8, rounding=ROUND_HALF_UP),
        macaulay_duration=mac_dur.quantize(_Q6, rounding=ROUND_HALF_UP),
        modified_duration=mod_dur.quantize(_Q6, rounding=ROUND_HALF_UP),
        convexity=convexity.quantize(_Q6, rounding=ROUND_HALF_UP),
        dv01=dv01.quantize(_Q6, rounding=ROUND_HALF_UP),
        price_elasticity=elasticity.quantize(_Q6, rounding=ROUND_HALF_UP),
    )


def price_portfolio(
    items: Iterable[PortfolioBondInput | tuple[BondSpec, date, Decimal | None, Decimal | None]],
) -> PortfolioValuationResult:
    """Value a batch of bonds and compute dirty-value-weighted portfolio risk aggregates."""
    results: list[ValuationResult] = []
    total_clean = _ZERO
    total_dirty = _ZERO
    total_ai = _ZERO
    total_dv01 = _ZERO
    w_ytm = _ZERO
    w_mac = _ZERO
    w_mod = _ZERO
    w_conv = _ZERO

    for item in items:
        if isinstance(item, PortfolioBondInput):
            res = price_bond(item.bond, item.settlement, ytm=item.ytm, clean_price=item.clean_price)
            units = item.notional_units
        else:
            bond, settlement, ytm, clean_price = item
            res = price_bond(bond, settlement, ytm=ytm, clean_price=clean_price)
            units = _ONE

        results.append(res)
        dirty_val = res.dirty_price * units
        total_clean += res.clean_price * units
        total_dirty += dirty_val
        total_ai += res.accrued_interest * units
        total_dv01 += res.dv01 * units
        w_ytm += res.ytm * dirty_val
        w_mac += res.macaulay_duration * dirty_val
        w_mod += res.modified_duration * dirty_val
        w_conv += res.convexity * dirty_val

    if total_dirty > _ZERO:
        agg_ytm = (w_ytm / total_dirty).quantize(_Q8, rounding=ROUND_HALF_UP)
        agg_mac = (w_mac / total_dirty).quantize(_Q6, rounding=ROUND_HALF_UP)
        agg_mod = (w_mod / total_dirty).quantize(_Q6, rounding=ROUND_HALF_UP)
        agg_conv = (w_conv / total_dirty).quantize(_Q6, rounding=ROUND_HALF_UP)
    else:
        agg_ytm = _ZERO.quantize(_Q8)
        agg_mac = _ZERO.quantize(_Q6)
        agg_mod = _ZERO.quantize(_Q6)
        agg_conv = _ZERO.quantize(_Q6)

    return PortfolioValuationResult(
        results=tuple(results),
        count=len(results),
        total_clean_value=total_clean.quantize(_Q6, rounding=ROUND_HALF_UP),
        total_dirty_value=total_dirty.quantize(_Q6, rounding=ROUND_HALF_UP),
        total_accrued_interest=total_ai.quantize(_Q6, rounding=ROUND_HALF_UP),
        total_dv01=total_dv01.quantize(_Q6, rounding=ROUND_HALF_UP),
        weighted_ytm=agg_ytm,
        weighted_macaulay_duration=agg_mac,
        weighted_modified_duration=agg_mod,
        weighted_convexity=agg_conv,
    )


def cashflow_schedule(bond: BondSpec, settlement: date, ytm: Decimal) -> list[CashFlowRow]:
    """Return future cashflows, discount factors, and present values for a bond."""
    ctx = _settlement_context(bond, settlement)
    if ytm <= -_ONE:
        raise ValueError("YTM cannot be <= -100%")

    if ctx.is_zero_coupon:
        df = _ONE / ((_ONE + ytm) ** ctx.t_zcb)
        pv = ctx.bond.face_value * df
        return [
            CashFlowRow(
                period=1,
                payment_date=ctx.bond.maturity_date,
                years_to_payment=ctx.t_zcb.quantize(_Q6, rounding=ROUND_HALF_UP),
                coupon=_ZERO.quantize(_Q6),
                principal=ctx.bond.face_value.quantize(_Q6, rounding=ROUND_HALF_UP),
                total_cashflow=ctx.bond.face_value.quantize(_Q6, rounding=ROUND_HALF_UP),
                discount_factor=df.quantize(_Q8, rounding=ROUND_HALF_UP),
                present_value=pv.quantize(_Q6, rounding=ROUND_HALF_UP),
            )
        ]

    period_rate = ytm / ctx.freq_dec
    if period_rate <= -_ONE:
        raise ValueError("Periodic yield cannot be <= -100%")
    one_plus_r = _ONE + period_rate
    rows: list[CashFlowRow] = []
    n = ctx.n_future
    for k, dt in enumerate(ctx.future_dates):
        exponent = ctx.w + Decimal(k)
        years = exponent / ctx.freq_dec
        principal = ctx.bond.face_value if k == n - 1 else _ZERO
        total_cf = ctx.period_coupon + principal
        df = _ONE / (one_plus_r ** exponent)
        pv = total_cf * df
        rows.append(
            CashFlowRow(
                period=k + 1,
                payment_date=dt,
                years_to_payment=years.quantize(_Q6, rounding=ROUND_HALF_UP),
                coupon=ctx.period_coupon.quantize(_Q6, rounding=ROUND_HALF_UP),
                principal=principal.quantize(_Q6, rounding=ROUND_HALF_UP),
                total_cashflow=total_cf.quantize(_Q6, rounding=ROUND_HALF_UP),
                discount_factor=df.quantize(_Q8, rounding=ROUND_HALF_UP),
                present_value=pv.quantize(_Q6, rounding=ROUND_HALF_UP),
            )
        )
    return rows


def scenario_yield_shock_matrix(
    bond: BondSpec,
    settlement: date,
    base_ytm: Decimal,
    shocks_bps: Sequence[int] = (-100, -75, -50, -25, -10, 0, 10, 25, 50, 75, 100),
) -> list[ScenarioShockRow]:
    """Evaluate full repricing and duration-convexity approximation across yield shocks."""
    base_res = price_bond(bond, settlement, ytm=base_ytm)
    base_dirty = dirty_price_from_ytm(bond, settlement, base_ytm)

    matrix: list[ScenarioShockRow] = []
    for shock_bps in shocks_bps:
        dy = Decimal(shock_bps) / _BPS_DIVISOR
        shocked_ytm = base_ytm + dy
        res = price_bond(bond, settlement, ytm=shocked_ytm)
        shocked_dirty = dirty_price_from_ytm(bond, settlement, shocked_ytm)
        price_chg = shocked_dirty - base_dirty
        pct_chg = (price_chg / base_dirty) * _HUNDRED
        approx_chg = base_dirty * (-base_res.modified_duration * dy + _HALF * base_res.convexity * (dy ** 2))
        matrix.append(
            ScenarioShockRow(
                shock_bps=shock_bps,
                shocked_ytm=res.ytm,
                clean_price=res.clean_price,
                dirty_price=res.dirty_price,
                price_change=price_chg.quantize(_Q6, rounding=ROUND_HALF_UP),
                pct_change=pct_chg.quantize(_Q6, rounding=ROUND_HALF_UP),
                duration_convexity_approx=approx_chg.quantize(_Q6, rounding=ROUND_HALF_UP),
                macaulay_duration=res.macaulay_duration,
                modified_duration=res.modified_duration,
                convexity=res.convexity,
                dv01=res.dv01,
            )
        )
    return matrix


def _interpolate_spot(tenors: Sequence[Decimal], rates: Sequence[Decimal], t: Decimal) -> Decimal:
    if t <= tenors[0]:
        return rates[0]
    if t >= tenors[-1]:
        return rates[-1]
    idx = bisect_right(tenors, t)
    t0, t1 = tenors[idx - 1], tenors[idx]
    r0, r1 = rates[idx - 1], rates[idx]
    if t1 == t0:
        return r0
    return r0 + (r1 - r0) * ((t - t0) / (t1 - t0))


def _tent_weight(t: Decimal, tenors: Sequence[Decimal], idx: int) -> Decimal:
    k = tenors[idx]
    if len(tenors) == 1:
        return _ONE
    if idx == 0:
        if t <= k:
            return _ONE
        k_next = tenors[1]
        return max(_ZERO, (k_next - t) / (k_next - k)) if t < k_next else _ZERO
    if idx == len(tenors) - 1:
        if t >= k:
            return _ONE
        k_prev = tenors[-2]
        return max(_ZERO, (t - k_prev) / (k - k_prev)) if t > k_prev else _ZERO
    k_prev = tenors[idx - 1]
    k_next = tenors[idx + 1]
    if t <= k_prev or t >= k_next:
        return _ZERO
    if t <= k:
        return (t - k_prev) / (k - k_prev)
    return (k_next - t) / (k_next - k)


def key_rate_durations(
    bond: BondSpec,
    settlement: date,
    base_ytm: Decimal,
    key_tenors: Sequence[Decimal] = (
        Decimal("1"),
        Decimal("2"),
        Decimal("3"),
        Decimal("5"),
        Decimal("7"),
        Decimal("10"),
        Decimal("20"),
        Decimal("30"),
    ),
    bump_bps: Decimal = _ONE,
) -> list[KeyRateDurationRow]:
    """Compute Key-Rate Durations via linear tent-function shifts across standard curve tenors."""
    ctx = _settlement_context(bond, settlement)
    sorted_tenors = tuple(sorted(key_tenors))
    dy = bump_bps / _BPS_DIVISOR

    if ctx.is_zero_coupon:
        cfs: list[tuple[Decimal, Decimal]] = [(ctx.t_zcb, ctx.bond.face_value)]
        freq_dec = _ONE
    else:
        freq_dec = ctx.freq_dec
        n = ctx.n_future
        cfs = [
            (
                (ctx.w + Decimal(k)) / freq_dec,
                ctx.period_coupon + (ctx.bond.face_value if k == n - 1 else _ZERO),
            )
            for k in range(n)
        ]

    base_dirty, _ = _pv_and_mac_dur(ctx, base_ytm)
    rows: list[KeyRateDurationRow] = []

    for idx, tenor in enumerate(sorted_tenors):
        p_up = _ZERO
        p_down = _ZERO
        for t_k, cf_k in cfs:
            wt = _tent_weight(t_k, sorted_tenors, idx)
            shift = dy * wt
            if ctx.is_zero_coupon:
                p_up += cf_k / ((_ONE + base_ytm + shift) ** t_k)
                p_down += cf_k / ((_ONE + base_ytm - shift) ** t_k)
            else:
                exp_k = t_k * freq_dec
                p_up += cf_k / ((_ONE + (base_ytm + shift) / freq_dec) ** exp_k)
                p_down += cf_k / ((_ONE + (base_ytm - shift) / freq_dec) ** exp_k)
        kr_dv01 = (p_down - p_up) / (_TWO * bump_bps)
        krd = (p_down - p_up) / (_TWO * base_dirty * dy)
        rows.append(
            KeyRateDurationRow(
                tenor_years=tenor,
                krd=krd.quantize(_Q6, rounding=ROUND_HALF_UP),
                kr_dv01=kr_dv01.quantize(_Q6, rounding=ROUND_HALF_UP),
            )
        )
    return rows


def spread_to_benchmark(
    bond: BondSpec,
    settlement: date,
    clean_price: Decimal,
    benchmark_ytm: Decimal,
) -> SpreadResult:
    """Solve bond YTM from clean price and compute spread to benchmark yield."""
    bond_ytm = solve_ytm(bond, settlement, clean_price)
    spread = bond_ytm - benchmark_ytm
    return SpreadResult(
        isin=bond.isin,
        bond_ytm=bond_ytm.quantize(_Q8, rounding=ROUND_HALF_UP),
        benchmark_ytm=benchmark_ytm.quantize(_Q8, rounding=ROUND_HALF_UP),
        spread=spread.quantize(_Q8, rounding=ROUND_HALF_UP),
        spread_bps=(spread * _BPS_DIVISOR).quantize(_Q6, rounding=ROUND_HALF_UP),
    )


def solve_z_spread(
    bond: BondSpec,
    settlement: date,
    clean_price: Decimal,
    spot_curve: Sequence[tuple[Decimal, Decimal]],
    tol: Decimal = Decimal("1e-12"),
) -> Decimal:
    """Solve constant Z-spread over a benchmark zero-coupon spot curve using hybrid Newton + bisection."""
    if not spot_curve:
        raise ValueError("spot_curve must contain at least one (tenor, rate) point")

    sorted_curve = sorted(spot_curve, key=lambda pt: pt[0])
    tenors = [pt[0] for pt in sorted_curve]
    rates = [pt[1] for pt in sorted_curve]

    ctx = _settlement_context(bond, settlement)
    target_dirty = clean_price + ctx.accrued_interest
    if target_dirty <= _ZERO:
        raise ValueError("Dirty price must be strictly positive")

    if ctx.is_zero_coupon:
        spot_t = _interpolate_spot(tenors, rates, ctx.t_zcb)
        cf_items = [(ctx.t_zcb, ctx.t_zcb, ctx.bond.face_value, spot_t)]
        freq_dec = _ONE
    else:
        freq_dec = ctx.freq_dec
        n = ctx.n_future
        cf_items = []
        for k in range(n):
            exp_k = ctx.w + Decimal(k)
            t_k = exp_k / freq_dec
            cf_k = ctx.period_coupon + (ctx.bond.face_value if k == n - 1 else _ZERO)
            spot_k = _interpolate_spot(tenors, rates, t_k)
            cf_items.append((t_k, exp_k, cf_k, spot_k))

    def pv_from_z(z: Decimal) -> Decimal:
        pv = _ZERO
        for t_k, exp_k, cf_k, spot_k in cf_items:
            if ctx.is_zero_coupon:
                base = _ONE + spot_k + z
                if base <= _ZERO:
                    raise ValueError("Discount factor base <= 0 in Z-spread solver")
                pv += cf_k / (base ** t_k)
            else:
                r_k = (spot_k + z) / freq_dec
                if r_k <= -_ONE:
                    raise ValueError("Periodic yield <= -100% in Z-spread solver")
                pv += cf_k / ((_ONE + r_k) ** exp_k)
        return pv

    min_spot = min(rates)
    low = max(Decimal("-0.50"), -min_spot - Decimal("0.20") if ctx.is_zero_coupon else -min_spot - Decimal("0.50"))
    if ctx.is_zero_coupon:
        low = max(low, -min_spot - Decimal("0.90"))
    else:
        low = max(low, -min_spot - ctx.freq_dec * Decimal("0.90"))
    high = Decimal("2.00")

    z = _ZERO
    eps = Decimal("1e-7")
    for _ in range(100):
        f_z = pv_from_z(z) - target_dirty
        if abs(f_z) < tol:
            return z.quantize(_Q8, rounding=ROUND_HALF_UP)
        f_up = pv_from_z(z + eps) - target_dirty
        df = (f_up - f_z) / eps
        if df == _ZERO:
            break
        z_next = z - f_z / df
        if low < z_next < high:
            z = z_next
        else:
            break

    f_low = pv_from_z(low) - target_dirty
    for _ in range(200):
        mid = (low + high) / _TWO
        f_mid = pv_from_z(mid) - target_dirty
        if abs(f_mid) < tol or (high - low) / _TWO < tol:
            return mid.quantize(_Q8, rounding=ROUND_HALF_UP)
        if (f_low < _ZERO and f_mid < _ZERO) or (f_low > _ZERO and f_mid > _ZERO):
            low, f_low = mid, f_mid
        else:
            high = mid
    return ((low + high) / _TWO).quantize(_Q8, rounding=ROUND_HALF_UP)
