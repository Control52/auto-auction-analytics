-- Заполнение календаря (dim_date) и времени суток (dim_time).
-- numbers(N) — встроенная таблица ClickHouse с числами 0..N-1.

-- dim_date: каждый день с 2025-01-01 по 2030-12-31.
-- 2191 = количество дней в этом периоде (6 лет, из них 2028 — високосный).
INSERT INTO auctions.dim_date
SELECT
    toYYYYMMDD(d) AS date_id,
    d AS date,
    toYear(d) AS year,
    toMonth(d) AS month,
    toDayOfMonth(d) AS day,
    toDayOfWeek(d) - 1 AS weekday   -- toDayOfWeek: 1 = понедельник, нам нужен 0
FROM (SELECT toDate('2025-01-01') + number AS d FROM numbers(2191));

-- dim_time: каждая минута суток, 24 * 60 = 1440 строк.
INSERT INTO auctions.dim_time
SELECT
    number AS time_id,
    intDiv(number, 60) AS hour,
    number % 60 AS minute
FROM numbers(1440);
