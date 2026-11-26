"""Запись в ClickHouse через HTTP (библиотека clickhouse-connect).

Таблицы и MV создают init-скрипты clickhouse/init/*.sql при первом старте контейнера,
здесь только запись и чтение. Подключение создаётся при первом обращении.
"""

from dataclasses import astuple, fields
from datetime import UTC, datetime
from typing import Any

import clickhouse_connect

from auction_gen.config import ClickHouseSettings
from auction_gen.generation.catalog import Catalog
from auction_gen.models import LotSale

CONNECT_TIMEOUT_SECONDS = 5  # сколько ждать установки соединения
QUERY_TIMEOUT_SECONDS = 30  # сколько ждать ответа на один запрос (вставка пачки)

LOT_COLUMNS = [field.name for field in fields(LotSale)]

# Если пачка уже была записана (повтор после сбоя), ClickHouse её отбросит.
# Эта настройка нужна, чтобы дубликат не попал и в агрегаты MV.
INSERT_SETTINGS = {"deduplicate_blocks_in_dependent_materialized_views": 1}


class ClickHouseRepository:
    def __init__(self, settings: ClickHouseSettings) -> None:
        self.settings = settings
        self._client: Any = None

    def _conn(self) -> Any:
        if self._client is None:
            self._client = clickhouse_connect.get_client(
                host=self.settings.host,
                port=self.settings.port,
                username=self.settings.user,
                password=self.settings.password,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                send_receive_timeout=QUERY_TIMEOUT_SECONDS,
            )
        return self._client

    def _table(self, name: str) -> str:
        return f"{self.settings.database}.{name}"

    def replace_catalog(self, catalog: Catalog) -> None:
        """Справочники небольшие: при каждом старте очищаем и пишем заново из catalog.py."""
        for table, records in (
            ("dim_auction", catalog.auctions),
            ("dim_model", catalog.models),
            ("dim_grade", catalog.grades),
        ):
            self._conn().command(f"TRUNCATE TABLE {self._table(table)}")
            self._conn().insert(
                self._table(table),
                [astuple(row) for row in records],
                column_names=[field.name for field in fields(records[0])],
            )

    def insert_lots(self, lots: list[LotSale]) -> None:
        if lots:
            self._conn().insert(
                self._table("fact_lot_sale"),
                [astuple(lot) for lot in lots],
                column_names=LOT_COLUMNS,
                settings=INSERT_SETTINGS,
            )

    def last_event_ts(self) -> datetime | None:
        # maxOrNull: у пустой таблицы обычный max вернул бы 1970-01-01, а нам нужен NULL
        sql = f"SELECT maxOrNull(event_ts) FROM {self._table('fact_lot_sale')}"
        result = self._conn().query(sql)
        value = result.result_rows[0][0]
        if value is None:
            return None
        if value.tzinfo is None:  # ClickHouse может вернуть время без пояса — это UTC
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
