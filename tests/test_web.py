from fastapi.testclient import TestClient

from web.app import app

client = TestClient(app)


def test_web_index_and_health():
    resp_index = client.get("/")
    assert resp_index.status_code == 200
    assert "Yubi Institutional Bond Pricing Workbench" in resp_index.text

    resp_health = client.get("/health")
    assert resp_health.status_code == 200
    assert resp_health.json()["decimal_precision"] == 50


def test_web_presets_and_price_endpoint():
    presets_resp = client.get("/api/presets")
    assert presets_resp.status_code == 200
    presets = presets_resp.json()["presets"]
    assert len(presets) == 3

    price_resp = client.post(
        "/api/price",
        json={
            "isin": "IN0020230085",
            "face_value": "1000",
            "coupon_rate": "0.0718",
            "frequency": 2,
            "issue_date": "2023-08-14",
            "maturity_date": "2033-08-14",
            "settlement_date": "2026-12-06",
            "day_count": "30/360",
            "mode": "ytm",
            "ytm": "0.0685",
            "benchmark_ytm": "0.0650",
        },
    )
    assert price_resp.status_code == 200
    data = price_resp.json()
    assert data["valuation"]["clean_price"] == "1017.330924"
    assert data["valuation"]["dv01"] == "0.535348"
    assert len(data["shocks"]) == 11
    assert len(data["cashflows"]) > 0
    assert len(data["krd"]) == 8


def test_web_batch_text_endpoint():
    sample_csv = client.get("/api/sample-csv").text
    resp = client.post("/api/batch/text", json={"content": sample_csv, "format": "csv"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"]["count"] == 3
    assert len(data["results"]) == 3
