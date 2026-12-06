from __future__ import annotations
import csv
from datetime import date
from decimal import Decimal
import io
import json
from pathlib import Path
from typing import Any, Sequence

from bond_engine.conventions import BondSpec, DayCountConvention
from bond_engine.pricing import PortfolioBondInput, PortfolioValuationResult, ValuationResult

_DAY_COUNT_ALIASES: dict[str, DayCountConvention] = {
    "30/360": DayCountConvention.THIRTY_360,
    "THIRTY_360": DayCountConvention.THIRTY_360,
    "ACT/360": DayCountConvention.ACT_360,
    "ACT_360": DayCountConvention.ACT_360,
    "ACT/365": DayCountConvention.ACT_365,
    "ACT_365": DayCountConvention.ACT_365,
    "ACT/ACT": DayCountConvention.ACT_ACT,
    "ACT_ACT": DayCountConvention.ACT_ACT,
}


def parse_day_count(raw: str) -> DayCountConvention:
    key = raw.strip().upper()
    if key in _DAY_COUNT_ALIASES:
        return _DAY_COUNT_ALIASES[key]
    raise ValueError(f"Unsupported day count convention: {raw!r}")


def _read_text_source(source: str | Path) -> str:
    if isinstance(source, Path):
        return source.read_text(encoding="utf-8")
    if "\n" not in source and "\r" not in source and len(source) < 512:
        candidate = Path(source)
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    return source


def _row_to_portfolio_input(row: dict[str, Any], row_num: int) -> PortfolioBondInput:
    def _req(name: str) -> str:
        val = row.get(name)
        if val is None or str(val).strip() == "":
            raise ValueError(f"Row {row_num}: missing required field '{name}'")
        return str(val).strip()

    isin = _req("isin")
    face_value = Decimal(_req("face_value"))
    coupon_rate = Decimal(_req("coupon_rate"))
    frequency = int(_req("frequency"))
    issue_date = date.fromisoformat(_req("issue_date"))
    maturity_date = date.fromisoformat(_req("maturity_date"))
    day_count = parse_day_count(str(row.get("day_count") or "ACT/ACT"))
    settlement_date = date.fromisoformat(_req("settlement_date"))

    raw_ytm = row.get("ytm")
    raw_clean = row.get("clean_price")
    ytm = Decimal(str(raw_ytm).strip()) if raw_ytm is not None and str(raw_ytm).strip() != "" else None
    clean_price = Decimal(str(raw_clean).strip()) if raw_clean is not None and str(raw_clean).strip() != "" else None
    if (ytm is None) == (clean_price is None):
        raise ValueError(f"Row {row_num} ({isin}): provide exactly one of 'ytm' or 'clean_price'")

    raw_units = row.get("notional_units")
    units = Decimal(str(raw_units).strip()) if raw_units is not None and str(raw_units).strip() != "" else Decimal("1")

    bond = BondSpec(
        isin=isin,
        face_value=face_value,
        coupon_rate=coupon_rate,
        frequency=frequency,
        issue_date=issue_date,
        maturity_date=maturity_date,
        day_count=day_count,
    )
    return PortfolioBondInput(
        bond=bond,
        settlement=settlement_date,
        ytm=ytm,
        clean_price=clean_price,
        notional_units=units,
    )


def load_portfolio_csv(source: str | Path) -> list[PortfolioBondInput]:
    """Load portfolio bond specifications from CSV text or a CSV file path."""
    text = _read_text_source(source).lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ValueError("CSV input is empty or missing header row")
    items: list[PortfolioBondInput] = []
    for idx, row in enumerate(reader, start=1):
        if not any(v is not None and str(v).strip() != "" for v in row.values()):
            continue
        items.append(_row_to_portfolio_input(row, idx))
    return items


def load_portfolio_json(source: str | Path) -> list[PortfolioBondInput]:
    """Load portfolio bond specifications from JSON text or a JSON file path."""
    payload = json.loads(_read_text_source(source))
    if isinstance(payload, dict) and "items" in payload:
        rows = payload["items"]
    elif isinstance(payload, list):
        rows = payload
    else:
        raise ValueError("JSON portfolio must be a list of bond objects or {'items': [...]}")
    return [_row_to_portfolio_input(row, idx) for idx, row in enumerate(rows, start=1)]


def export_results_csv(
    results: PortfolioValuationResult | Sequence[ValuationResult],
    path: str | Path | None = None,
) -> str:
    """Serialize valuation results to CSV with exact stringified Decimal precision."""
    rows = results.results if isinstance(results, PortfolioValuationResult) else results
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "isin",
            "clean_price",
            "dirty_price",
            "accrued_interest",
            "ytm",
            "macaulay_duration",
            "modified_duration",
            "convexity",
            "dv01",
            "price_elasticity",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.isin,
                str(r.clean_price),
                str(r.dirty_price),
                str(r.accrued_interest),
                str(r.ytm),
                str(r.macaulay_duration),
                str(r.modified_duration),
                str(r.convexity),
                str(r.dv01),
                str(r.price_elasticity),
            ]
        )
    content = buf.getvalue()
    if path is not None:
        Path(path).write_text(content, encoding="utf-8")
    return content


def export_results_json(
    portfolio: PortfolioValuationResult,
    path: str | Path | None = None,
) -> str:
    """Serialize portfolio valuation summary and per-bond metrics to JSON."""
    payload = {
        "summary": {
            "count": portfolio.count,
            "total_clean_value": str(portfolio.total_clean_value),
            "total_dirty_value": str(portfolio.total_dirty_value),
            "total_accrued_interest": str(portfolio.total_accrued_interest),
            "total_dv01": str(portfolio.total_dv01),
            "weighted_ytm": str(portfolio.weighted_ytm),
            "weighted_macaulay_duration": str(portfolio.weighted_macaulay_duration),
            "weighted_modified_duration": str(portfolio.weighted_modified_duration),
            "weighted_convexity": str(portfolio.weighted_convexity),
        },
        "results": [
            {
                "isin": r.isin,
                "clean_price": str(r.clean_price),
                "dirty_price": str(r.dirty_price),
                "accrued_interest": str(r.accrued_interest),
                "ytm": str(r.ytm),
                "macaulay_duration": str(r.macaulay_duration),
                "modified_duration": str(r.modified_duration),
                "convexity": str(r.convexity),
                "dv01": str(r.dv01),
                "price_elasticity": str(r.price_elasticity),
            }
            for r in portfolio.results
        ],
    }
    content = json.dumps(payload, indent=2)
    if path is not None:
        Path(path).write_text(content, encoding="utf-8")
    return content
