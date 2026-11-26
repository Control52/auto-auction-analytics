-- Агрегаты в реальном времени.
--
-- Как это работает: у каждого агрегата есть таблица-хранилище (SummingMergeTree)
-- и материализованное представление (MV). MV — это «триггер на вставку»: каждая пачка,
-- записанная в fact_lot_sale, сразу проходит через SELECT из MV, и результат
-- дописывается в таблицу-хранилище.
--
-- SummingMergeTree при фоновом слиянии складывает строки с одинаковым ключом ORDER BY.
-- Слияние происходит не сразу, поэтому при чтении всё равно пишем sum(...) и GROUP BY.
-- Среднее храним как сумму и количество: avg = sum(сумма) / sum(количество).
-- Считаем только проданные машины (sale_status = 'sold').
--
-- Повтор пачки после сбоя: fact_lot_sale сам отбрасывает дубликат, но MV при этом
-- всё равно сработала бы. Поэтому у таблиц-хранилищ тоже есть окно дедупликации,
-- а генератор вставляет с настройкой deduplicate_blocks_in_dependent_materialized_views = 1.


-- MV_SALES_HOURLY: продажи за каждый час на каждой площадке.
CREATE TABLE IF NOT EXISTS auctions.sales_hourly
(
    hour       DateTime('UTC'),
    auction_id UInt16,
    sold_count UInt64,
    sales_usd  UInt64
)
ENGINE = SummingMergeTree
PARTITION BY toYYYYMM(hour)
ORDER BY (hour, auction_id)
SETTINGS non_replicated_deduplication_window = 100;

CREATE MATERIALIZED VIEW IF NOT EXISTS auctions.mv_sales_hourly
TO auctions.sales_hourly AS
SELECT
    toStartOfHour(event_ts) AS hour,
    auction_id,
    count() AS sold_count,
    sum(final_price_usd) AS sales_usd
FROM auctions.fact_lot_sale
WHERE sale_status = 'sold'
GROUP BY hour, auction_id;


-- MV_MODEL_DAILY: проданные машины каждой модели за день и средняя цена.
CREATE TABLE IF NOT EXISTS auctions.model_daily
(
    day        Date,
    model_id   UInt16,
    sold_count UInt64,
    sales_usd  UInt64   -- средняя цена = sales_usd / sold_count
)
ENGINE = SummingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (day, model_id)
SETTINGS non_replicated_deduplication_window = 100;

CREATE MATERIALIZED VIEW IF NOT EXISTS auctions.mv_model_daily
TO auctions.model_daily AS
SELECT
    toDate(event_ts) AS day,
    model_id,
    count() AS sold_count,
    sum(final_price_usd) AS sales_usd
FROM auctions.fact_lot_sale
WHERE sale_status = 'sold'
GROUP BY day, model_id;


-- MV_YEAR_DAILY: по дням и году выпуска — количество, средняя цена, средний пробег.
CREATE TABLE IF NOT EXISTS auctions.year_daily
(
    day              Date,
    manufacture_year UInt16,
    sold_count       UInt64,
    sales_usd        UInt64,   -- средняя цена  = sales_usd / sold_count
    mileage_km_sum   UInt64    -- средний пробег = mileage_km_sum / sold_count
)
ENGINE = SummingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (day, manufacture_year)
SETTINGS non_replicated_deduplication_window = 100;

CREATE MATERIALIZED VIEW IF NOT EXISTS auctions.mv_year_daily
TO auctions.year_daily AS
SELECT
    toDate(event_ts) AS day,
    manufacture_year,
    count() AS sold_count,
    sum(final_price_usd) AS sales_usd,
    sum(mileage_km) AS mileage_km_sum
FROM auctions.fact_lot_sale
WHERE sale_status = 'sold'
GROUP BY day, manufacture_year;
