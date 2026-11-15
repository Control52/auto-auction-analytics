from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from ui.app import app

client = TestClient(app)


def test_panel_and_static_assets():
    assert client.get("/").status_code == 200
    assert "Автоаукционы" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


@pytest.mark.parametrize(
    "params",
    [
        {"table": "system.users"},
        {"table": "x; DROP TABLE x"},
        {"limit": 10000},
        {"agg": "unknown"},
        {"sale_status": "unknown"},
        {"is_anomaly": 3},
        {"table": "dim_model", "agg": "hour"},
        {"from_ts": "2026-02-01T00:00:00Z", "to_ts": "2026-01-01T00:00:00Z"},
    ],
)
def test_invalid_queries_rejected_before_accessing_database(params):
    with patch("ui.app.query") as query:
        assert client.get("/api/data", params=params).status_code in (400, 422)
        query.assert_not_called()


def test_filters_parameterized_and_utc_normalized():
    with patch("ui.app.query", return_value=(["lot_sale_id"], [["x"]])) as query:
        response = client.get(
            "/api/data",
            params={
                "search": "' OR 1=1 --",
                "sale_status": "sold",
                "auction_id": 2,
                "from_ts": "2026-01-01T09:00:00+09:00",
            },
        )
    assert response.status_code == 200
    sql, params = query.call_args.args
    assert "OR 1=1" not in sql and "{search:String}" in sql
    assert params["from_ts"].hour == 0
    assert "lot_sales" in sql


def test_dimension_switch_and_raw_fact_use_final():
    with patch("ui.app.query", return_value=(["auction_id"], [[1]])) as query:
        assert client.get("/api/data?table=dim_auction").status_code == 200
        assert "dim_auction FINAL" in query.call_args.args[0]
        assert client.get("/api/data?table=fact_lot_sale").status_code == 200
        assert "fact_lot_sale FINAL" in query.call_args.args[0]


def test_disconnected_services_do_not_break_status_page():
    with (
        patch("ui.app.query", side_effect=OSError("offline")),
        patch("ui.app.httpx.request", side_effect=__import__("httpx").ConnectError("offline")),
        patch("ui.app.httpx.get", side_effect=__import__("httpx").ConnectError("offline")),
    ):
        response = client.get("/api/status")
    assert response.status_code == 200
    assert not any(response.json()[key]["ok"] for key in ("clickhouse", "superset", "generator"))


def test_rate_validation():
    for size in (0, -1, 1000001):
        assert client.post("/api/control", json={"batch_size": size}).status_code == 422
