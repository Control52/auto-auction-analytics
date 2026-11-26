"""Панель стенда: состояние сервисов, просмотр данных, управление генератором и логи."""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

import clickhouse_connect
import httpx
from auction_gen.config import ClickHouseSettings
from clickhouse_connect.driver.exceptions import ClickHouseError
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

app = FastAPI(title="Автоаукционы — состояние платформы")
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
CH = ClickHouseSettings()
CONTROL = os.environ.get("GENERATOR_CONTROL_URL", "http://localhost:9100")
SUPERSET = os.environ.get("SUPERSET_URL", "http://localhost:8088")
PROJECT = os.environ.get("COMPOSE_PROJECT_NAME", "auto-auction-analytics")
TABLES = (
    "lot_sales",
    "fact_lot_sale",
    "dim_auction",
    "dim_model",
    "dim_grade",
    "sales_hourly",
    "model_daily",
    "year_daily",
)
# как сортировать таблицы, у которых нет event_ts
ORDERING = {
    "dim_auction": "auction_id",
    "dim_model": "model_id",
    "dim_grade": "grade_id",
    "sales_hourly": "hour DESC, auction_id",
    "model_daily": "day DESC, model_id",
    "year_daily": "day DESC, manufacture_year",
}


@app.exception_handler(ClickHouseError)
async def database_error(request: Request, exc: ClickHouseError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": f"ClickHouse: {exc}"})


def query(sql: str, params: dict[str, Any] | None = None) -> tuple[list[str], list[Any]]:
    with clickhouse_connect.get_client(
        host=CH.host,
        port=CH.port,
        username=CH.user,
        password=CH.password,
        database=CH.database,
        connect_timeout=3,
        send_receive_timeout=15,
    ) as client:
        result = client.query(sql, parameters=params)
        return result.column_names, result.result_rows


def source(table: str) -> str:
    if table not in TABLES:
        raise HTTPException(400, "Неизвестная таблица")
    return f"{CH.database}.{table}"


def control_request(method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    try:
        response = httpx.request(method, f"{CONTROL}{path}", json=payload, timeout=4)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(503, f"Генератор недоступен: {exc}") from exc


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/control")
def control_get() -> Any:
    return control_request("GET", "/rate")


class Rate(BaseModel):
    batch_size: int = Field(ge=1, le=1000000)


@app.post("/api/control")
def control_set(payload: Rate) -> Any:
    return control_request("POST", "/rate", payload.model_dump())


@app.post("/api/control/stop")
def control_stop() -> Any:
    return control_request("POST", "/stop")


@app.get("/api/status")
def status() -> dict[str, Any]:
    output: dict[str, Any] = {"poll_seconds": 3}
    started = time.perf_counter()
    try:
        _, rows = query(
            f"SELECT count(), minOrNull(event_ts), maxOrNull(event_ts), "
            f"uniqExact(auction_id) FROM {source('fact_lot_sale')}"
        )
        total, first, last, auctions = rows[0]
        output["clickhouse"] = {
            "ok": True,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        }
        output["data"] = {
            "rows_total": total,
            "first_timestamp": first,
            "max_timestamp": last,
            "auctions": auctions,
        }
    except Exception as exc:  # noqa: BLE001 - service failures become panel status
        output["clickhouse"] = {"ok": False, "error": str(exc)}
        output["data"] = {}
    try:
        current = control_get()
        output["generator"] = {**current, "ok": current.get("mode") not in ("error", "stopped")}
    except HTTPException as exc:
        output["generator"] = {"ok": False, "error": exc.detail}
    try:
        response = httpx.get(f"{SUPERSET}/health", timeout=3)
        output["superset"] = {"ok": response.status_code == 200}
    except httpx.HTTPError as exc:
        output["superset"] = {"ok": False, "error": str(exc)}
    return output


@app.get("/api/tables")
def tables() -> dict[str, Any]:
    output = []
    for table in TABLES:
        _, rows = query(f"SELECT count() FROM {source(table)}")
        output.append({"table": table, "rows": rows[0][0]})
    return {"tables": output}


@app.get("/api/filter-options")
def filter_options() -> dict[str, Any]:
    output: dict[str, Any] = {}
    for table, key, label in (
        ("dim_auction", "auction_id", "name"),
        ("dim_model", "model_id", "concat(brand, ' ', model)"),
        ("dim_grade", "grade_id", "grade_code"),
    ):
        _, rows = query(f"SELECT {key}, {label} FROM {source(table)} ORDER BY {key}")
        output[key] = [{"id": row[0], "label": row[1]} for row in rows]
    _, rows = query(f"SELECT DISTINCT country FROM {source('dim_auction')} ORDER BY country")
    output["country"] = [row[0] for row in rows]
    _, rows = query(f"SELECT DISTINCT brand FROM {source('dim_model')} ORDER BY brand")
    output["brand"] = [row[0] for row in rows]
    return output


@app.get("/api/data")
def data(
    table: str = "lot_sales",
    limit: Annotated[int, Query(ge=1, le=500)] = 20,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    auction_id: int | None = None,
    model_id: int | None = None,
    grade_id: int | None = None,
    sale_status: Literal["sold", "unsold"] | None = None,
    is_anomaly: Annotated[int | None, Query(ge=0, le=1)] = None,
    country: str | None = None,
    brand: str | None = None,
    search: str | None = None,
    agg: Literal["minute", "hour", "day"] | None = None,
) -> dict[str, Any]:
    selected = source(table)
    is_fact = table in ("fact_lot_sale", "lot_sales")
    if not is_fact and (
        agg
        or any(
            value is not None
            for value in (
                from_ts,
                to_ts,
                auction_id,
                model_id,
                grade_id,
                sale_status,
                is_anomaly,
                country,
                brand,
                search,
            )
        )
    ):
        raise HTTPException(400, "Фильтры доступны для результатов торгов")
    if is_fact and (country or brand or search):
        selected = source("lot_sales")
    conditions: list[str] = []
    params: dict[str, Any] = {"limit": limit}
    for key, value, kind in (
        ("auction_id", auction_id, "UInt32"),
        ("model_id", model_id, "UInt32"),
        ("grade_id", grade_id, "UInt32"),
        ("sale_status", sale_status, "String"),
        ("is_anomaly", is_anomaly, "UInt8"),
        ("country", country, "String"),
        ("brand", brand, "String"),
    ):
        if value is not None:
            conditions.append(f"{key} = {{{key}:{kind}}}")
            params[key] = value
    for key, value, operator in (("from_ts", from_ts, ">="), ("to_ts", to_ts, "<=")):
        if value is not None:
            if value.tzinfo is None:
                value = value.replace(tzinfo=UTC)
            conditions.append(f"event_ts {operator} {{{key}:DateTime64(3, 'UTC')}}")
            params[key] = value.astimezone(UTC)
    if search:
        conditions.append(
            "concat(auction_name, ' ', brand, ' ', model, ' ', country) ILIKE {search:String}"
        )
        params["search"] = f"%{search}%"
    if from_ts and to_ts:
        lower = from_ts.replace(tzinfo=UTC) if from_ts.tzinfo is None else from_ts
        upper = to_ts.replace(tzinfo=UTC) if to_ts.tzinfo is None else to_ts
        if lower > upper:
            raise HTTPException(400, "Начало периода позже окончания")
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    if agg:
        bucket = {"minute": "toStartOfMinute", "hour": "toStartOfHour", "day": "toStartOfDay"}[agg]
        sql = f"""SELECT {bucket}(event_ts) AS bucket, count() AS lots,
            countIf(sale_status = 'sold') AS sold,
            round(100.0 * sold / lots, 2) AS sold_pct,
            sumIf(final_price_usd, sale_status = 'sold') AS sales_usd,
            round(avgOrNullIf(final_price_usd, sale_status = 'sold'), 2) AS avg_price_usd,
            round(quantileOrNullIf(0.5)(final_price_usd, sale_status = 'sold'), 2)
                AS median_price_usd,
            countIf(is_anomaly = 1) AS anomalies
            FROM {selected}{where} GROUP BY bucket ORDER BY bucket DESC LIMIT {{limit:UInt32}}"""
    else:
        ordering = "event_ts DESC, lot_sale_id" if is_fact else ORDERING[table]
        sql = f"SELECT * FROM {selected}{where} ORDER BY {ordering} LIMIT {{limit:UInt32}}"
    columns, rows = query(sql, params)
    return {"columns": columns, "rows": rows, "row_count": len(rows), "agg": agg}


def docker_get(path: str) -> Any:
    transport = httpx.HTTPTransport(uds=os.environ.get("DOCKER_SOCK", "/var/run/docker.sock"))
    with httpx.Client(transport=transport, base_url="http://docker", timeout=5) as client:
        response = client.get(path)
        response.raise_for_status()
        return response


def project_containers() -> list[dict[str, Any]]:
    filters = json.dumps({"label": [f"com.docker.compose.project={PROJECT}"]})
    return docker_get("/containers/json?" + urlencode({"all": "1", "filters": filters})).json()


@app.get("/api/containers")
def containers() -> dict[str, Any]:
    try:
        return {
            "containers": [
                {"id": c["Id"], "name": c["Names"][0].lstrip("/"), "state": c["State"]}
                for c in project_containers()
            ]
        }
    except (httpx.HTTPError, OSError) as exc:
        return {"containers": [], "error": f"Логи Docker недоступны: {exc}"}


@app.get("/api/logs")
def logs(name: str, tail: Annotated[int, Query(ge=10, le=5000)] = 300) -> dict[str, str]:
    try:
        matches = [c for c in project_containers() if name in [n.lstrip("/") for n in c["Names"]]]
        if not matches:
            raise HTTPException(404, "Контейнер этого проекта не найден")
        raw = docker_get(
            f"/containers/{matches[0]['Id']}/logs?stdout=1&stderr=1&tail={tail}"
        ).content
        output = bytearray()
        while len(raw) >= 8 and raw[0] in (0, 1, 2) and raw[1:4] == b"\0\0\0":
            size = int.from_bytes(raw[4:8], "big")
            output.extend(raw[8 : 8 + size])
            raw = raw[8 + size :]
        output.extend(raw)
        return {"logs": output.decode("utf-8", errors="replace")}
    except (httpx.HTTPError, OSError) as exc:
        raise HTTPException(503, f"Логи Docker недоступны: {exc}") from exc
