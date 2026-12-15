# Аналитика торгов на автоаукционах

End-to-end система сбора и анализа потоковых данных: генератор событий → ClickHouse →
Superset и Jupyter. Вся система поднимается одной командой `docker compose up`.

**Предметная область** (свой вариант): результаты торгов на автоаукционах мира — 11 площадок
в Японии (5), США (3), Южной Корее (2) и Великобритании (1), 40 моделей автомобилей 17 марок,
японская шкала оценок состояния (S, 6, 5, 4.5, 4, 3.5, 3, 2, 1 и битые R, RA).
Одно событие — результат торгов по одному лоту (одной машине): стартовая и итоговая цена,
число ставок, продан или нет.

## Архитектура

```mermaid
flowchart LR
    G["Генератор<br/>Python 3.13"] -- "INSERT пачками<br/>раз в 2 с" --> CH[("ClickHouse<br/>факт + справочники<br/>+ 3 MV")]
    CH --> S["Superset<br/>дашборд"]
    CH --> J["Jupyter<br/>ноутбук"]
    CH --> UI["Панель стенда<br/>FastAPI"]
    S --- PG[("Postgres<br/>метаданные Superset")]
    S --- R[("Redis<br/>кэш Superset")]
    UI -. "статус, стоп" .-> G
```

| Сервис | Что делает |
|---|---|
| `clickhouse` | Хранит все события. Схема создаётся init-скриптами из [clickhouse/init](clickhouse/init) при первом старте |
| `generator` | Генерирует историю за последние 30 дней, затем живой поток: пачка лотов раз в 2 секунды |
| `superset` | BI: дашборд создаётся автоматически при старте ([superset/dashboard.py](superset/dashboard.py)) |
| `superset-db` | Postgres с метаданными Superset (пользователи, графики, дашборды) |
| `superset-cache` | Redis — кэш результатов запросов Superset |
| `jupyter` | Jupyter Lab с ноутбуком [notebooks/auction_analysis.ipynb](notebooks/auction_analysis.ipynb) |
| `ui` | Панель стенда: состояние сервисов, просмотр таблиц и MV, остановка генератора, логи |

Порядок старта задан через `depends_on` с `condition: service_healthy`: генератор, Superset
и Jupyter ждут, пока ClickHouse ответит на healthcheck, поэтому не падают при старте.

## Запуск

Нужен Docker Desktop (или Docker Engine) с Compose.

```bash
cp .env.example .env        # в PowerShell: Copy-Item .env.example .env
docker compose up -d --build
docker compose ps           # все сервисы должны стать healthy
```

Первый запуск скачивает образы и догружает историю за 30 дней (~4 млн строк, несколько минут —
прогресс виден в панели на порту 8000). Дальше идёт живой поток. Чтобы история грузилась
быстрее, перед первым запуском уменьшите `GENERATOR_BACKFILL_DAYS` в `.env`.

```bash
docker compose logs -f generator     # живой поток: «Записано лотов: 3 ...» каждые 2 секунды
docker compose down                  # остановить; данные остаются в volumes
docker compose up -d                 # запустить снова — генератор продолжит с последнего лота
docker compose down -v               # остановить и удалить все данные
```

## Порты и логины

Значения по умолчанию из [.env.example](.env.example). Все пароли задаются только в `.env`.

| Сервис | Адрес | Логин / пароль |
|---|---|---|
| Superset | http://localhost:8088 | `admin` / `admin` |
| Дашборд | http://localhost:8088/superset/dashboard/auctions/ | — |
| Jupyter | http://localhost:8888 | токен `auction-notebook` |
| Панель стенда | http://localhost:8000 | — |
| ClickHouse (HTTP) | http://localhost:8123 | `default` / `auction-local` |
| ClickHouse (native) | localhost:9000 | `default` / `auction-local` |
| Статус генератора | http://localhost:9100/rate | — |
| Postgres Superset | только внутри сети compose | `superset` / `superset-local` |

## Данные

Схема «звезда»: таблица фактов и 5 справочников.

| Таблица | Поля | Кто заполняет |
|---|---|---|
| `fact_lot_sale` | lot_sale_id, auction_id, model_id, grade_id, date_id, time_id, event_ts, lot_number, manufacture_year, mileage_km, start_price_usd, final_price_usd, bids_count, sale_status, is_anomaly | генератор |
| `dim_auction` | auction_id, name, city, country, trading_weekday | генератор |
| `dim_model` | model_id, brand, model, body_type, fuel_type | генератор |
| `dim_grade` | grade_id, grade_code, is_accident | генератор |
| `dim_date` | date_id, date, year, month, day, weekday | init-скрипт (2025–2030) |
| `dim_time` | time_id, hour, minute | init-скрипт (1440 минут суток) |

- `fact_lot_sale`: движок `MergeTree`, `PARTITION BY toYYYYMM(event_ts)` (партиция — месяц),
  `ORDER BY (auction_id, event_ts)` — чаще всего фильтруем по площадке и периоду.
- `date_id` (ГГГГММДД) и `time_id` (минута суток) ClickHouse вычисляет сам из `event_ts`
  (`MATERIALIZED`-колонки). Время хранится в UTC.
- `lot_sales` — представление: факт сразу с названиями из справочников (для Superset и панели).
- Если генератор повторит пачку после сбоя (retry), ClickHouse узнает её по контрольной сумме
  и не запишет второй раз — ни в факт, ни в MV (`non_replicated_deduplication_window`).

### Материализованные представления

MV срабатывают на каждую вставку в `fact_lot_sale` и дописывают агрегаты в таблицы
на `SummingMergeTree` ([03_materialized_views.sql](clickhouse/init/03_materialized_views.sql)).
Считаются только проданные машины.

| MV → таблица | Агрегат |
|---|---|
| `mv_sales_hourly` → `sales_hourly` | продано машин и сумма продаж за каждый час на каждой площадке |
| `mv_model_daily` → `model_daily` | продано машин каждой модели за день и средняя цена |
| `mv_year_daily` → `year_daily` | по дням и году выпуска: количество, средняя цена, средний пробег |

Проверить, что MV наполняется в реальном времени (выполнить дважды с паузой):

```sql
SELECT max(hour), sum(sold_count), sum(sales_usd) FROM auctions.sales_hourly;
```

## Генератор

Код в [generator/src/auction_gen](generator/src/auction_gen).

- **Реалистичные значения:** поля лота связаны. Старше машина → больше пробег;
  цена = базовая цена модели × скидка за возраст × скидка за пробег × коэффициент оценки × тренд.
  Число ставок зависит от оценки; меньше 5 ставок — лот не продан (`unsold`, итоговая цена 0).
- **Суточная сезонность:** активность каждой площадки — колокол вокруг 13:00 местного времени,
  ночью почти ноль. У каждой площадки свой торговый день недели. Площадки в разных часовых поясах,
  поэтому поток не прекращается круглые сутки.
- **Тренд:** цены растут на 5% в год.
- **Аномалии** (2% лотов, флаг `is_anomaly`): цена в 4–7 раз выше стартовой, скрученный пробег,
  битая машина по цене целой, «война ставок».
- **Запись пачками:** история пишется пачками по `GENERATOR_BATCH_SIZE` строк,
  живой поток — пачкой раз в `GENERATOR_INTERVAL_SECONDS`.
- **Отказы базы:** повтор записи с растущей паузой (retry с exponential backoff,
  [retry.py](generator/src/auction_gen/retry.py)).
- **Graceful shutdown:** по SIGINT/SIGTERM (`docker compose stop`) генератор дописывает
  текущую пачку и завершается.
- **Перезапуск:** продолжает с последнего записанного в базу лота.

Настройки (`.env`):

| Переменная | По умолчанию | Смысл |
|---|---|---|
| `GENERATOR_INTERVAL_SECONDS` | 2.0 | как часто пишется пачка в живом потоке |
| `GENERATOR_LOTS_AT_PEAK` | 1000 | интенсивность: лотов в минуту, если все площадки на пике |
| `GENERATOR_BACKFILL_DAYS` | 30 | за сколько дней сгенерировать историю при первом запуске |
| `GENERATOR_BATCH_SIZE` | 1000 | строк в одной вставке при загрузке истории |
| `GENERATOR_SEED` | 42 | seed генератора случайных чисел (воспроизводимость) |
| `GENERATOR_ANOMALY_PROBABILITY` | 0.02 | доля лотов-аномалий |
| `GENERATOR_RETRY_*` | 5 попыток, 0.5 → 30 с, ×2 | параметры повтора при ошибке записи |

## Superset

При `docker compose up` контейнер сам выполняет миграции, создаёт администратора, подключение
к ClickHouse (драйвер `clickhouse-connect`) и дашборд «Автоаукционы: торги в реальном времени»:

- 3 KPI (Big Number): продано машин, средняя цена, заложенные аномалии;
- временной ряд «Продажи по часам» — **по данным MV** `sales_hourly`;
- круговая диаграмма «Продажи по странам»;
- таблица «Топ-10 моделей по продажам»;
- фильтры «Период» и «Страна»; автообновление каждые 10 секунд.

![Дашборд Superset](docs/screenshots/superset_dashboard.png)

Фильтр «Страна = Япония» применяется ко всем графикам, включая график по MV:

![Дашборд с фильтром](docs/screenshots/superset_filter_japan.png)

## Jupyter

Ноутбук [notebooks/auction_analysis.ipynb](notebooks/auction_analysis.ipynb) подключается
к ClickHouse и содержит 6 запросов, 5 графиков и выводы:

1. суточная динамика по странам — пики сдвинуты на часовой пояс площадок;
2. год выпуска → цена и пробег (запрос к MV `year_daily`);
3. оценка состояния → цена и доля проданных;
4. поиск заложенных аномалий **по значениям полей** (флаг `is_anomaly` — только для проверки):
   точность ~99.9%, полнота ~88%.

![Jupyter](docs/screenshots/jupyter_notebook.png)

![Суточная динамика](docs/screenshots/jupyter_daily.png)

![Поиск аномалий](docs/screenshots/jupyter_anomalies.png)

## Панель стенда

http://localhost:8000 — состояние ClickHouse, Superset и генератора, просмотр таблиц и MV
с фильтрами, остановка генератора, логи контейнеров.

![Панель стенда](docs/screenshots/ui_panel.png)

## Структура репозитория

```
clickhouse/init/        SQL: таблицы, календарь, материализованные представления
generator/              генератор (Python-пакет auction_gen, зависимости через uv)
  src/auction_gen/
    generation/         справочники, сезонность, метрики лота, аномалии, сборка пачки
    repository/         запись в ClickHouse и в память
    service/            основной цикл: история → живой поток
    config.py, retry.py, control.py, cli.py
superset/               образ Superset: настройки, автонастройка, создание дашборда
jupyter/                образ Jupyter
notebooks/              ноутбук с анализом
ui/                     панель стенда (FastAPI + HTML/JS)
demos/                  пошаговые демо генератора
docker-compose.yml, Dockerfile, .env.example
```

## Разработка без Docker

```bash
uv sync --project generator
uv run --project generator ruff check .                  # линтер
uv run --project generator python demos/01_in_memory.py  # одна пачка без базы
```
