from __future__ import annotations
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from bond_engine.conventions import BondSpec
from bond_engine.io import (
    export_results_csv,
    load_portfolio_csv,
    load_portfolio_json,
    parse_day_count,
)
from bond_engine.pricing import (
    cashflow_schedule,
    dirty_price_from_ytm,
    key_rate_durations,
    price_bond,
    price_portfolio,
    scenario_yield_shock_matrix,
    solve_z_spread,
    spread_to_benchmark,
)

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="Yubi High-Precision Bond Pricing Workbench",
    version="1.0.0",
    description="50-digit Decimal fixed-income analytics, pricing, and risk engine.",
)

PRESET_BONDS: list[dict[str, Any]] = [
    {
        "id": "in-gsec",
        "label": "Indian G-Sec 7.18% 2033",
        "isin": "IN0020230085",
        "currency": "INR",
        "face_value": "1000",
        "coupon_rate": "0.0718",
        "frequency": 2,
        "issue_date": "2023-08-14",
        "maturity_date": "2033-08-14",
        "settlement_date": "2026-12-06",
        "day_count": "30/360",
        "ytm": "0.0685",
        "benchmark_ytm": "0.0650",
    },
    {
        "id": "us-treasury",
        "label": "US Treasury 4.25% 2034",
        "isin": "US912828ZT04",
        "currency": "USD",
        "face_value": "100",
        "coupon_rate": "0.0425",
        "frequency": 2,
        "issue_date": "2024-05-15",
        "maturity_date": "2034-05-15",
        "settlement_date": "2026-12-06",
        "day_count": "ACT/ACT",
        "ytm": "0.0685",
        "benchmark_ytm": "0.0410",
    },
    {
        "id": "in-zcb",
        "label": "Zero-Coupon Strip 2028",
        "isin": "IN0020250011",
        "currency": "INR",
        "face_value": "1000",
        "coupon_rate": "0.0000",
        "frequency": 0,
        "issue_date": "2025-01-10",
        "maturity_date": "2028-01-10",
        "settlement_date": "2026-12-06",
        "day_count": "ACT/365",
        "ytm": "0.0685",
        "benchmark_ytm": "0.0630",
    },
]

DEFAULT_SPOT_CURVE: list[tuple[Decimal, Decimal]] = [
    (Decimal("1"), Decimal("0.0610")),
    (Decimal("2"), Decimal("0.0620")),
    (Decimal("3"), Decimal("0.0630")),
    (Decimal("5"), Decimal("0.0645")),
    (Decimal("7"), Decimal("0.0655")),
    (Decimal("10"), Decimal("0.0665")),
    (Decimal("20"), Decimal("0.0680")),
    (Decimal("30"), Decimal("0.0690")),
]

SAMPLE_CSV = (
    "isin,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count,settlement_date,ytm,clean_price,notional_units\n"
    "IN0020230085,1000,0.0718,2,2023-08-14,2033-08-14,30/360,2026-12-06,0.0685,,10\n"
    "US912828ZT04,100,0.0425,2,2024-05-15,2034-05-15,ACT/ACT,2026-12-06,,84.700642,100\n"
    "IN0020250011,1000,0.0000,0,2025-01-10,2028-01-10,ACT/365,2026-12-06,0.0685,,5\n"
)


class PriceRequest(BaseModel):
    isin: str = Field(default="IN0020230085")
    face_value: str = Field(default="1000")
    coupon_rate: str = Field(default="0.0718")
    frequency: int = Field(default=2)
    issue_date: str = Field(default="2023-08-14")
    maturity_date: str = Field(default="2033-08-14")
    settlement_date: str = Field(default="2026-12-06")
    day_count: str = Field(default="30/360")
    mode: str = Field(default="ytm")  # "ytm" or "clean_price"
    ytm: str | None = Field(default="0.0685")
    clean_price: str | None = Field(default=None)
    benchmark_ytm: str = Field(default="0.0650")


class BatchTextRequest(BaseModel):
    content: str
    format: str = Field(default="csv")


@app.get("/", response_class=HTMLResponse)
def serve_index() -> HTMLResponse:
    index_path = BASE_DIR / "index.html"
    return HTMLResponse(content=index_path.read_text(encoding="utf-8"))


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "engine": "yubi-bond-pricing", "decimal_precision": 50}


@app.get("/api/presets")
def get_presets() -> dict[str, Any]:
    return {"presets": PRESET_BONDS, "sample_csv": SAMPLE_CSV}


@app.get("/api/sample-csv", response_class=PlainTextResponse)
def get_sample_csv() -> PlainTextResponse:
    return PlainTextResponse(
        content=SAMPLE_CSV,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="sample_portfolio.csv"'},
    )


@app.post("/api/price")
def api_price(req: PriceRequest) -> JSONResponse:
    try:
        bond = BondSpec(
            isin=req.isin.strip() or "CUSTOM000001",
            face_value=Decimal(req.face_value),
            coupon_rate=Decimal(req.coupon_rate),
            frequency=int(req.frequency),
            issue_date=date.fromisoformat(req.issue_date),
            maturity_date=date.fromisoformat(req.maturity_date),
            day_count=parse_day_count(req.day_count),
        )
        settlement = date.fromisoformat(req.settlement_date)
        mode = req.mode.strip().lower()
        if mode == "ytm":
            if not req.ytm:
                raise ValueError("ytm is required when mode='ytm'")
            res = price_bond(bond, settlement, ytm=Decimal(req.ytm))
        elif mode == "clean_price":
            if not req.clean_price:
                raise ValueError("clean_price is required when mode='clean_price'")
            res = price_bond(bond, settlement, clean_price=Decimal(req.clean_price))
        else:
            raise ValueError("mode must be 'ytm' or 'clean_price'")

        resolved_ytm = res.ytm
        bench_ytm = Decimal(req.benchmark_ytm) if req.benchmark_ytm else Decimal("0.0650")
        spr = spread_to_benchmark(bond, settlement, res.clean_price, bench_ytm)
        z_spread = solve_z_spread(bond, settlement, res.clean_price, DEFAULT_SPOT_CURVE)
        shocks = scenario_yield_shock_matrix(bond, settlement, resolved_ytm)
        cfs = cashflow_schedule(bond, settlement, resolved_ytm)
        krds = key_rate_durations(bond, settlement, resolved_ytm)

        # Build 21-point Price-vs-Yield convexity curve (-400 bps to +400 bps around solved YTM)
        base_dirty = dirty_price_from_ytm(bond, settlement, resolved_ytm)
        curve_points: list[dict[str, Any]] = []
        for step in range(-10, 11):
            dy = Decimal(step * 40) / Decimal("10000")
            y_pt = resolved_ytm + dy
            if y_pt <= Decimal("-0.95"):
                continue
            d_pt = dirty_price_from_ytm(bond, settlement, y_pt)
            c_pt = d_pt - res.accrued_interest
            linear_approx = base_dirty * (Decimal("1") - res.modified_duration * dy)
            curve_points.append(
                {
                    "ytm_pct": float((y_pt * Decimal("100")).quantize(Decimal("0.0001"))),
                    "dirty_price": float(d_pt.quantize(Decimal("0.0001"))),
                    "clean_price": float(c_pt.quantize(Decimal("0.0001"))),
                    "linear_duration_price": float(linear_approx.quantize(Decimal("0.0001"))),
                }
            )

        return JSONResponse(
            {
                "valuation": {
                    "isin": res.isin,
                    "clean_price": str(res.clean_price),
                    "dirty_price": str(res.dirty_price),
                    "accrued_interest": str(res.accrued_interest),
                    "ytm": str(res.ytm),
                    "ytm_pct": str((res.ytm * Decimal("100")).quantize(Decimal("0.0001"))),
                    "macaulay_duration": str(res.macaulay_duration),
                    "modified_duration": str(res.modified_duration),
                    "convexity": str(res.convexity),
                    "dv01": str(res.dv01),
                    "price_elasticity": str(res.price_elasticity),
                },
                "spread": {
                    "benchmark_ytm_pct": str((spr.benchmark_ytm * Decimal("100")).quantize(Decimal("0.0001"))),
                    "spread_bps": str(spr.spread_bps),
                    "z_spread_bps": str((z_spread * Decimal("10000")).quantize(Decimal("0.01"))),
                },
                "curve": curve_points,
                "shocks": [
                    {
                        "shock_bps": row.shock_bps,
                        "shocked_ytm_pct": str((row.shocked_ytm * Decimal("100")).quantize(Decimal("0.0001"))),
                        "clean_price": str(row.clean_price),
                        "dirty_price": str(row.dirty_price),
                        "price_change": str(row.price_change),
                        "pct_change": str(row.pct_change),
                        "approx_change": str(row.duration_convexity_approx),
                        "dv01": str(row.dv01),
                    }
                    for row in shocks
                ],
                "cashflows": [
                    {
                        "period": row.period,
                        "payment_date": row.payment_date.isoformat(),
                        "years": str(row.years_to_payment),
                        "coupon": str(row.coupon),
                        "principal": str(row.principal),
                        "total_cashflow": str(row.total_cashflow),
                        "discount_factor": str(row.discount_factor),
                        "present_value": str(row.present_value),
                    }
                    for row in cfs
                ],
                "krd": [
                    {
                        "tenor": f"{row.tenor_years}Y",
                        "krd": str(row.krd),
                        "kr_dv01": str(row.kr_dv01),
                    }
                    for row in krds
                ],
            }
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _portfolio_response(raw_text: str, fmt: str) -> JSONResponse:
    fmt_norm = fmt.strip().lower()
    if fmt_norm == "json":
        items = load_portfolio_json(raw_text)
    else:
        items = load_portfolio_csv(raw_text)
    port = price_portfolio(items)
    csv_out = export_results_csv(port)
    return JSONResponse(
        {
            "summary": {
                "count": port.count,
                "total_clean_value": str(port.total_clean_value),
                "total_dirty_value": str(port.total_dirty_value),
                "total_accrued_interest": str(port.total_accrued_interest),
                "total_dv01": str(port.total_dv01),
                "weighted_ytm_pct": str((port.weighted_ytm * Decimal("100")).quantize(Decimal("0.0001"))),
                "weighted_macaulay_duration": str(port.weighted_macaulay_duration),
                "weighted_modified_duration": str(port.weighted_modified_duration),
                "weighted_convexity": str(port.weighted_convexity),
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
                for r in port.results
            ],
            "csv": csv_out,
        }
    )


@app.post("/api/batch/text")
def api_batch_text(req: BatchTextRequest) -> JSONResponse:
    try:
        return _portfolio_response(req.content, req.format)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/batch/upload")
async def api_batch_upload(
    file: UploadFile = File(...),
    fmt: str = Query(default="auto"),
) -> JSONResponse:
    try:
        raw_bytes = await file.read()
        raw_text = raw_bytes.decode("utf-8")
        detected = fmt
        if fmt == "auto":
            filename = (file.filename or "").lower()
            detected = "json" if filename.endswith(".json") or raw_text.lstrip().startswith(("[", "{")) else "csv"
        return _portfolio_response(raw_text, detected)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("web.app:app", host="0.0.0.0", port=8000, reload=False)
