"""Автоматическое создание дашборда «Автоаукционы» через REST API Superset.

entrypoint.sh запускает этот скрипт в фоне рядом с сервером Superset. Скрипт ждёт,
пока сервер ответит, и создаёт: наборы данных (datasets) → графики (charts) →
дашборд с фильтрами. Если дашборд уже есть (повторный запуск), ничего не делает.
Чтобы пересоздать дашборд, удалите его в интерфейсе Superset и перезапустите контейнер.
"""

import json
import os
import sys
import time

import requests

API = "http://localhost:8088/api/v1"
CONNECTION_NAME = "Auto auctions"  # подключение к ClickHouse, его создаёт bootstrap.py
SCHEMA = os.environ["CLICKHOUSE_DATABASE"]
DASHBOARD_SLUG = "auctions"  # адрес дашборда: /superset/dashboard/auctions/
DASHBOARD_TITLE = "Автоаукционы: торги в реальном времени"
REFRESH_SECONDS = 10  # дашборд сам перезапрашивает данные — видно живой поток
DEFAULT_PERIOD = "Last week"  # период по умолчанию в фильтре времени
WAIT_FOR_SERVER_SECONDS = 300  # сколько ждать запуска сервера Superset
REQUEST_TIMEOUT_SECONDS = 60
GRID_WIDTH = 12  # ширина сетки дашборда Superset в колонках
CHART_HEIGHT = 50  # высота графика в условных единицах сетки
KPI_HEIGHT = 25

# Набор данных поверх MV: агрегаты по часам + название площадки и страна из справочника.
# sum(...) нужен, потому что SummingMergeTree складывает строки не сразу, а при слиянии.
SALES_HOURLY_SQL = f"""
SELECT s.hour AS hour, a.name AS auction_name, a.country AS country,
       sum(s.sold_count) AS sold_count, sum(s.sales_usd) AS sales_usd
FROM {SCHEMA}.sales_hourly AS s
LEFT JOIN {SCHEMA}.dim_auction AS a ON a.auction_id = s.auction_id
GROUP BY hour, auction_name, country
"""

session = requests.Session()


def call(method: str, path: str, payload: dict | None = None) -> dict:
    response = session.request(method, API + path, json=payload, timeout=REQUEST_TIMEOUT_SECONDS)
    if response.status_code >= 400:
        raise RuntimeError(f"{method} {path}: {response.status_code} {response.text[:500]}")
    return response.json()


def wait_for_server() -> None:
    deadline = time.monotonic() + WAIT_FOR_SERVER_SECONDS
    while time.monotonic() < deadline:
        try:
            if requests.get("http://localhost:8088/health", timeout=5).ok:
                return
        except requests.RequestException:
            pass  # сервер ещё запускается: соединение отклонено или ответ не пришёл вовремя
        time.sleep(3)
    sys.exit("Superset не запустился — дашборд не создан")


def login() -> None:
    token = call(
        "POST",
        "/security/login",
        {
            "username": os.environ["SUPERSET_ADMIN_USER"],
            "password": os.environ["SUPERSET_ADMIN_PASSWORD"],
            "provider": "db",
        },
    )["access_token"]
    session.headers["Authorization"] = f"Bearer {token}"
    session.headers["X-CSRFToken"] = call("GET", "/security/csrf_token/")["result"]


def find(resource: str, column: str, value: str) -> int | None:
    """id объекта по значению поля (например, дашборд по slug) или None."""
    query = f"(filters:!((col:{column},opr:eq,value:'{value}')))"
    result = call("GET", f"/{resource}/?q={query}")["result"]
    return result[0]["id"] if result else None


def create_dataset(name: str, sql: str | None = None) -> int:
    """Физический набор данных (таблица/представление) или виртуальный (SQL-запрос)."""
    existing = find("dataset", "table_name", name)
    if existing:
        return existing
    database_id = find("database", "database_name", CONNECTION_NAME)
    payload = {"database": database_id, "schema": SCHEMA, "table_name": name}
    if sql:
        payload["sql"] = sql
    return call("POST", "/dataset/", payload)["id"]


def metric(sql: str, label: str) -> dict:
    """Метрика графика, записанная SQL-выражением ClickHouse."""
    return {"expressionType": "SQL", "sqlExpression": sql, "label": label}


def period(column: str) -> dict:
    """Фильтр по времени. Сам период подставит фильтр дашборда «Период»."""
    return {
        "clause": "WHERE",
        "expressionType": "SIMPLE",
        "subject": column,
        "operator": "TEMPORAL_RANGE",
        "comparator": "No filter",
    }


def create_chart(name: str, dataset_id: int, params: dict) -> int:
    payload = {
        "slice_name": name,
        "viz_type": params["viz_type"],
        "datasource_id": dataset_id,
        "datasource_type": "table",
        "params": json.dumps(params),
    }
    return call("POST", "/chart/", payload)["id"]


def create_charts(lots: int, hourly: int) -> list[tuple[int, int, int]]:
    """Создать графики. Возвращает (id графика, ширина, высота) по порядку раскладки."""
    sold = metric("countIf(sale_status = 'sold')", "Продано машин")
    avg_price = metric("round(avgIf(final_price_usd, sale_status = 'sold'))", "Средняя цена, $")
    anomalies = metric("sum(is_anomaly)", "Заложенных аномалий")
    kpi = {"viz_type": "big_number_total", "y_axis_format": "SMART_NUMBER"}
    charts = [
        (
            create_chart(
                "Продано машин",
                lots,
                {**kpi, "metric": sold, "adhoc_filters": [period("event_ts")]},
            ),
            4,
            KPI_HEIGHT,
        ),
        (
            create_chart(
                "Средняя цена продажи, $",
                lots,
                {**kpi, "metric": avg_price, "adhoc_filters": [period("event_ts")]},
            ),
            4,
            KPI_HEIGHT,
        ),
        (
            create_chart(
                "Заложенные аномалии",
                lots,
                {**kpi, "metric": anomalies, "adhoc_filters": [period("event_ts")]},
            ),
            4,
            KPI_HEIGHT,
        ),
        (
            create_chart(
                "Продажи по часам, $ (из MV)",
                hourly,
                {
                    "viz_type": "echarts_timeseries_line",
                    "x_axis": "hour",
                    "time_grain_sqla": "PT1H",
                    "metrics": [metric("sum(sales_usd)", "Продажи, $")],
                    "groupby": [],
                    "adhoc_filters": [period("hour")],
                    "row_limit": 10000,
                    "rich_tooltip": True,
                    "y_axis_format": "SMART_NUMBER",
                },
            ),
            GRID_WIDTH,
            CHART_HEIGHT,
        ),
        (
            create_chart(
                "Продажи по странам",
                lots,
                {
                    "viz_type": "pie",
                    "groupby": ["country"],
                    "metric": sold,
                    "adhoc_filters": [period("event_ts")],
                    "row_limit": 100,
                    "show_legend": True,
                    "show_labels": True,
                    "label_type": "key_percent",
                },
            ),
            5,
            CHART_HEIGHT,
        ),
        (
            create_chart(
                "Топ-10 моделей по продажам",
                lots,
                {
                    "viz_type": "table",
                    "query_mode": "aggregate",
                    "groupby": ["brand", "model"],
                    "metrics": [sold, avg_price],
                    "timeseries_limit_metric": sold,
                    "order_desc": True,
                    "row_limit": 10,
                    "adhoc_filters": [period("event_ts")],
                },
            ),
            7,
            CHART_HEIGHT,
        ),
    ]
    return charts


def layout(charts: list[tuple[int, int, int]]) -> dict:
    """Раскладка: графики идут строками, в строке суммарная ширина не больше 12 колонок."""
    position = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
    }
    row_id, row_width = None, GRID_WIDTH
    for chart_id, width, height in charts:
        if row_width + width > GRID_WIDTH:  # не помещается — начинаем новую строку
            row_id, row_width = f"ROW-{chart_id}", 0
            position["GRID_ID"]["children"].append(row_id)
            position[row_id] = {
                "type": "ROW",
                "id": row_id,
                "children": [],
                "parents": ["ROOT_ID", "GRID_ID"],
                "meta": {"background": "BACKGROUND_TRANSPARENT"},
            }
        key = f"CHART-{chart_id}"
        position[row_id]["children"].append(key)
        position[key] = {
            "type": "CHART",
            "id": key,
            "children": [],
            "parents": ["ROOT_ID", "GRID_ID", row_id],
            "meta": {"chartId": chart_id, "width": width, "height": height},
        }
        row_width += width
    return position


def native_filters(lots: int, chart_ids: list[int]) -> list[dict]:
    """Фильтры дашборда: период и страна. Действуют на все графики."""
    common = {
        "type": "NATIVE_FILTER",
        "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
        "chartsInScope": chart_ids,
        "tabsInScope": [],
        "cascadeParentIds": [],
        "description": "",
    }
    return [
        {
            **common,
            "id": "NATIVE_FILTER-period",
            "name": "Период",
            "filterType": "filter_time",
            "targets": [{}],
            "controlValues": {},
            "defaultDataMask": {
                "extraFormData": {"time_range": DEFAULT_PERIOD},
                "filterState": {"value": DEFAULT_PERIOD},
            },
        },
        {
            **common,
            "id": "NATIVE_FILTER-country",
            "name": "Страна",
            "filterType": "filter_select",
            "targets": [{"datasetId": lots, "column": {"name": "country"}}],
            "controlValues": {
                "multiSelect": True,
                "enableEmptyFilter": False,
                "defaultToFirstItem": False,
                "inverseSelection": False,
                "searchAllOptions": False,
            },
            "defaultDataMask": {"extraFormData": {}, "filterState": {}},
        },
    ]


def main() -> None:
    wait_for_server()
    login()
    if find("dashboard", "slug", DASHBOARD_SLUG):
        print("Дашборд уже существует — пропускаем")
        return
    lots = create_dataset("lot_sales")
    hourly = create_dataset("sales_hourly_by_auction", SALES_HOURLY_SQL)
    charts = create_charts(lots, hourly)
    chart_ids = [chart_id for chart_id, _, _ in charts]
    dashboard_id = call(
        "POST",
        "/dashboard/",
        {
            "dashboard_title": DASHBOARD_TITLE,
            "slug": DASHBOARD_SLUG,
            "published": True,
            "position_json": json.dumps(layout(charts)),
            "json_metadata": json.dumps(
                {
                    "refresh_frequency": REFRESH_SECONDS,
                    "native_filter_configuration": native_filters(lots, chart_ids),
                    "color_scheme": "supersetColors",
                }
            ),
        },
    )["id"]
    for chart_id in chart_ids:  # привязать графики к дашборду
        call("PUT", f"/chart/{chart_id}", {"dashboards": [dashboard_id]})
    print(f"Дашборд создан: http://localhost:8088/superset/dashboard/{DASHBOARD_SLUG}/")


if __name__ == "__main__":
    main()
