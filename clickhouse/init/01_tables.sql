-- Таблицы схемы «звезда»: 5 справочников + таблица фактов.
-- Скрипт выполняется один раз — при первом старте контейнера ClickHouse
-- (когда volume с данными ещё пустой).

CREATE DATABASE IF NOT EXISTS auctions;

-- Справочники площадок, моделей и оценок заполняет генератор при каждом старте
-- (берёт из catalog.py). Поэтому здесь только структура.

CREATE TABLE IF NOT EXISTS auctions.dim_auction
(
    auction_id      UInt16,
    name            String,
    city            String,
    country         LowCardinality(String),
    trading_weekday UInt8   -- 0 = понедельник ... 6 = воскресенье
)
ENGINE = MergeTree
ORDER BY auction_id;

CREATE TABLE IF NOT EXISTS auctions.dim_model
(
    model_id  UInt16,
    brand     LowCardinality(String),
    model     String,
    body_type LowCardinality(String),
    fuel_type LowCardinality(String)
)
ENGINE = MergeTree
ORDER BY model_id;

CREATE TABLE IF NOT EXISTS auctions.dim_grade
(
    grade_id    UInt16,
    grade_code  String,
    is_accident UInt8   -- 1 = битая машина (оценки R, RA)
)
ENGINE = MergeTree
ORDER BY grade_id;

-- Календарь и время суток — не зависят от генератора, заполняются в 02_calendar.sql.

CREATE TABLE IF NOT EXISTS auctions.dim_date
(
    date_id UInt32,   -- ГГГГММДД, например 20261127
    date    Date,
    year    UInt16,
    month   UInt8,
    day     UInt8,
    weekday UInt8     -- 0 = понедельник ... 6 = воскресенье
)
ENGINE = MergeTree
ORDER BY date_id;

CREATE TABLE IF NOT EXISTS auctions.dim_time
(
    time_id UInt16,   -- минута суток 0..1439
    hour    UInt8,
    minute  UInt8
)
ENGINE = MergeTree
ORDER BY time_id;

-- Факт: одна строка = результат торгов по одному лоту.
CREATE TABLE IF NOT EXISTS auctions.fact_lot_sale
(
    lot_sale_id      UUID,
    auction_id       UInt16,
    model_id         UInt16,
    grade_id         UInt16,
    event_ts         DateTime('UTC'),
    -- date_id и time_id генератор не присылает: ClickHouse сам считает их из event_ts
    -- при вставке (MATERIALIZED) и хранит рядом, чтобы делать JOIN с dim_date и dim_time.
    date_id          UInt32 MATERIALIZED toYYYYMMDD(event_ts),
    time_id          UInt16 MATERIALIZED toHour(event_ts) * 60 + toMinute(event_ts),
    lot_number       UInt32,
    manufacture_year UInt16,
    mileage_km       UInt32,
    start_price_usd  UInt32,
    final_price_usd  UInt32,   -- у непроданных (unsold) = 0
    bids_count       UInt16,
    sale_status      LowCardinality(String),   -- 'sold' или 'unsold'
    is_anomaly       UInt8     -- 1 = заложенный генератором выброс
)
ENGINE = MergeTree
-- Одна партиция = один месяц: старые месяцы можно целиком удалить или не читать.
PARTITION BY toYYYYMM(event_ts)
-- Чаще всего фильтруем по площадке и периоду — по ним и сортируем.
ORDER BY (auction_id, event_ts)
-- Если генератор повторит ту же самую пачку после сбоя (retry), ClickHouse узнает её
-- по контрольной сумме и не запишет второй раз. Помним последние 100 пачек.
SETTINGS non_replicated_deduplication_window = 100;

-- Удобное представление: факт сразу с названиями из справочников.
-- Используется в Superset и в панели UI для фильтров по стране, бренду и т.п.
CREATE VIEW IF NOT EXISTS auctions.lot_sales AS
SELECT
    f.lot_sale_id AS lot_sale_id,
    f.event_ts AS event_ts,
    f.date_id AS date_id,
    f.time_id AS time_id,
    f.auction_id AS auction_id,
    a.name AS auction_name,
    a.city AS city,
    a.country AS country,
    f.model_id AS model_id,
    m.brand AS brand,
    m.model AS model,
    m.body_type AS body_type,
    m.fuel_type AS fuel_type,
    f.grade_id AS grade_id,
    g.grade_code AS grade_code,
    g.is_accident AS is_accident,
    f.lot_number AS lot_number,
    f.manufacture_year AS manufacture_year,
    f.mileage_km AS mileage_km,
    f.start_price_usd AS start_price_usd,
    f.final_price_usd AS final_price_usd,
    f.bids_count AS bids_count,
    f.sale_status AS sale_status,
    f.is_anomaly AS is_anomaly
FROM auctions.fact_lot_sale AS f
LEFT JOIN auctions.dim_auction AS a ON a.auction_id = f.auction_id
LEFT JOIN auctions.dim_model AS m ON m.model_id = f.model_id
LEFT JOIN auctions.dim_grade AS g ON g.grade_id = f.grade_id;
