"""ReplacingMergeTree + FINAL reads provide logical deduplication after retries."""

from dataclasses import astuple, fields
from datetime import UTC
from typing import Any

import clickhouse_connect

from auction_gen.config import ClickHouseSettings
from auction_gen.generation.catalog import Catalog
from auction_gen.models import LotSale
from auction_gen.repository.base import Checkpoint

LOT_COLUMNS = [field.name for field in fields(LotSale)]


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
                connect_timeout=5,
                send_receive_timeout=30,
            )
        return self._client

    def ensure_schema(self) -> None:
        db = self.settings.database
        conn = self._conn()
        conn.command(f"CREATE DATABASE IF NOT EXISTS {db}")
        schemas = {
            "dim_auction": (
                "auction_id UInt32, name String, city String, country String, "
                "trading_weekday UInt8",
                "auction_id",
            ),
            "dim_model": (
                "model_id UInt32, brand String, model String, body_type String, fuel_type String",
                "model_id",
            ),
            "dim_grade": ("grade_id UInt32, grade_code String, is_accident UInt8", "grade_id"),
        }
        for table, (columns, key) in schemas.items():
            conn.command(
                f"CREATE TABLE IF NOT EXISTS {db}.{table} ({columns}) "
                f"ENGINE = ReplacingMergeTree ORDER BY {key}"
            )
        conn.command(f"""CREATE TABLE IF NOT EXISTS {db}.fact_lot_sale (
            lot_sale_id UUID, auction_id UInt32, model_id UInt32, grade_id UInt32,
            event_ts DateTime64(3, 'UTC'), lot_number UInt64, manufacture_year UInt16,
            mileage_km UInt32, start_price_usd UInt64, final_price_usd UInt64,
            bids_count UInt32, sale_status LowCardinality(String), is_anomaly UInt8
        ) ENGINE = ReplacingMergeTree
        PARTITION BY toYYYYMM(event_ts) ORDER BY (auction_id, event_ts, lot_sale_id)""")
        conn.command(f"""CREATE TABLE IF NOT EXISTS {db}.generator_checkpoint (
            stream String, next_ts DateTime64(3, 'UTC'), fingerprint String
        ) ENGINE = ReplacingMergeTree(next_ts) ORDER BY stream""")
        # All consumers use this view: retries are invisible even before background merges.
        projection = ", ".join(f"f.{column} AS {column}" for column in LOT_COLUMNS)
        conn.command(f"""CREATE OR REPLACE VIEW {db}.lot_sales AS
        SELECT {projection}, a.name AS auction_name, a.city AS city, a.country AS country,
            m.brand AS brand, m.model AS model, m.body_type AS body_type,
            m.fuel_type AS fuel_type, g.grade_code AS grade_code, g.is_accident AS is_accident
        FROM (SELECT * FROM {db}.fact_lot_sale FINAL) AS f
        LEFT JOIN (SELECT * FROM {db}.dim_auction FINAL) AS a USING (auction_id)
        LEFT JOIN (SELECT * FROM {db}.dim_model FINAL) AS m USING (model_id)
        LEFT JOIN (SELECT * FROM {db}.dim_grade FINAL) AS g USING (grade_id)""")

    def upsert_catalog(self, catalog: Catalog) -> None:
        for table, records in (
            ("dim_auction", catalog.auctions),
            ("dim_model", catalog.models),
            ("dim_grade", catalog.grades),
        ):
            self._conn().insert(
                f"{self.settings.database}.{table}",
                [astuple(row) for row in records],
                column_names=[field.name for field in fields(records[0])],
            )

    def insert_lots(self, lots: list[LotSale]) -> None:
        if lots:
            self._conn().insert(
                f"{self.settings.database}.fact_lot_sale",
                [astuple(lot) for lot in lots],
                column_names=LOT_COLUMNS,
            )

    def checkpoint(self) -> Checkpoint | None:
        rows = (
            self._conn()
            .query(
                f"SELECT next_ts, fingerprint FROM "
                f"{self.settings.database}.generator_checkpoint FINAL "
                "WHERE stream = 'default'"
            )
            .result_rows
        )
        if not rows:
            return None
        at, fingerprint = rows[0]
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        return Checkpoint(at.astimezone(UTC), fingerprint)

    def save_checkpoint(self, value: Checkpoint) -> None:
        self._conn().insert(
            f"{self.settings.database}.generator_checkpoint",
            [("default", value.next_ts, value.fingerprint)],
            column_names=["stream", "next_ts", "fingerprint"],
        )

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
