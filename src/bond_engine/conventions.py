from __future__ import annotations
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, getcontext
from enum import Enum
from functools import lru_cache
import calendar

getcontext().prec = 50


class DayCountConvention(str, Enum):
    THIRTY_360 = "30/360"
    ACT_360 = "ACT/360"
    ACT_365 = "ACT/365"
    ACT_ACT = "ACT/ACT"


@dataclass(frozen=True)
class BondSpec:
    isin: str
    face_value: Decimal
    coupon_rate: Decimal
    frequency: int
    issue_date: date
    maturity_date: date
    day_count: DayCountConvention = DayCountConvention.ACT_ACT


def _add_months(d: date, months: int) -> date:
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def year_fraction(d1: date, d2: date, conv: DayCountConvention, period_end: date | None = None, freq: int = 2) -> Decimal:
    if d2 <= d1:
        return Decimal("0")
    if conv == DayCountConvention.THIRTY_360:
        day1 = min(d1.day, 30)
        day2 = 30 if (d2.day == 31 and day1 == 30) else d2.day
        days = (d2.year - d1.year) * 360 + (d2.month - d1.month) * 30 + (day2 - day1)
        return Decimal(days) / Decimal(360)
    actual_days = Decimal((d2 - d1).days)
    if conv == DayCountConvention.ACT_360:
        return actual_days / Decimal(360)
    if conv == DayCountConvention.ACT_365:
        return actual_days / Decimal(365)
    if conv == DayCountConvention.ACT_ACT:
        if period_end and period_end > d1 and freq > 0:
            period_days = Decimal((period_end - d1).days)
            return actual_days / (period_days * Decimal(freq))
        return actual_days / Decimal("365.25")
    raise ValueError(f"Unsupported day count convention: {conv}")


@lru_cache(maxsize=4096)
def generate_schedule(bond: BondSpec) -> tuple[date, ...]:
    """Generate and cache the immutable coupon payment schedule for a BondSpec."""
    if bond.maturity_date <= bond.issue_date:
        raise ValueError("maturity_date must be strictly after issue_date")
    if bond.frequency == 0:
        return (bond.maturity_date,)
    if 12 % bond.frequency != 0:
        raise ValueError("frequency must divide 12 (1, 2, 4, 12) or be 0")
    step_months = 12 // bond.frequency
    dates: list[date] = []
    cur = bond.maturity_date
    idx = 0
    while cur > bond.issue_date:
        dates.append(cur)
        idx += 1
        cur = _add_months(bond.maturity_date, -idx * step_months)
    dates.reverse()
    return tuple(dates)
