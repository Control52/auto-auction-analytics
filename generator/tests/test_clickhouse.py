"""Optional real SQL checks using embedded ClickHouse (pip install chdb)."""

import json
from datetime import datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from auction_gen.config import ClickHouseSettings
from auction_gen.repository.clickhouse import ClickHouseRepository


@pytest.fixture
def repository(tmp_path):
    session_module = pytest.importorskip("chdb.session")
    session = session_module.Session(str(tmp_path / "clickhouse"))

    class Client:
        def __init__(self):
            self.session = session

        def command(self, sql):
            session.query(sql)

        def query(self, sql):
            result = json.loads(str(session.query(sql, "JSON")))
            data = result["data"]
            rows = [[row[c["name"]] for c in result["meta"]] for row in data]
            if "next_ts" in sql:
                for row in rows:
                    row[0] = datetime.fromisoformat(row[0])
            return SimpleNamespace(result_rows=rows)

        def insert(self, table, rows, column_names):
            def encode(value):
                if isinstance(value, datetime):
                    return value.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                if isinstance(value, UUID):
                    return str(value)
                raise TypeError(type(value))

            data = "\n".join(
                json.dumps(dict(zip(column_names, row, strict=True)), default=encode)
                for row in rows
            )
            session.query(f"INSERT INTO {table} FORMAT JSONEachRow\n{data}")

        def close(self):
            pass

    repo = ClickHouseRepository(ClickHouseSettings(_env_file=None, database="test_auctions"))
    repo._client = Client()
    yield repo
    session.close()


def test_schema_dedup_join_and_checkpoint(repository, make_service, at):
    service = make_service(repository)
    service.run_once()
    repository.ensure_schema()
    repository.upsert_catalog(service.catalog)
    lots = service.generator.generate_batch(at)
    repository.insert_lots(lots)
    client = repository._conn()
    assert client.query("SELECT count() FROM test_auctions.fact_lot_sale FINAL").result_rows[0][
        0
    ] == len(lots)
    assert (
        client.query("SELECT count() FROM test_auctions.dim_auction FINAL").result_rows[0][0] == 11
    )
    assert client.query(
        "SELECT count() FROM test_auctions.lot_sales WHERE brand != ''"
    ).result_rows[0][0] == len(lots)
    ids = client.query(
        "SELECT auction_id, model_id, grade_id FROM test_auctions.lot_sales LIMIT 1"
    ).result_rows[0]
    assert all(value > 0 for value in ids)
    assert repository.checkpoint().fingerprint == service.fingerprint
    assert repository.checkpoint().next_ts > at


def test_panel_queries_run_against_clickhouse(repository, make_service, monkeypatch):
    from fastapi.testclient import TestClient
    from ui import app as panel

    service = make_service(repository)
    service.run_once()
    client = repository._conn()

    # Execute the panel's actual SQL, including bound parameters, in ClickHouse.
    session = client.session

    def panel_query(sql, params=None):
        params = dict(params or {})
        for key, value in params.items():
            if isinstance(value, datetime):
                params[key] = value.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        result = json.loads(str(session.query(sql, "JSON", params=params)))
        columns = [field["name"] for field in result["meta"]]
        return columns, [[row[key] for key in columns] for row in result["data"]]

    monkeypatch.setattr(panel, "CH", repository.settings)
    monkeypatch.setattr(panel, "query", panel_query)
    api = TestClient(panel.app)
    assert len(api.get("/api/tables").json()["tables"]) == 5
    assert len(api.get("/api/filter-options").json()["auction_id"]) == 11
    for table in panel.TABLES:
        response = api.get("/api/data", params={"table": table})
        assert response.status_code == 200 and response.json()["rows"]
    for agg in ("minute", "hour", "day"):
        response = api.get("/api/data", params={"agg": agg})
        assert response.status_code == 200 and response.json()["rows"]
    response = api.get(
        "/api/data",
        params={
            "search": "Toyota",
            "country": "Япония",
            "sale_status": "sold",
            "from_ts": "2026-01-01T00:00:00Z",
        },
    )
    assert response.status_code == 200
