#!/usr/bin/env bash
# Запуск Superset: всё, что нужно сделать до старта сервера, делается автоматически.
set -euo pipefail

superset db upgrade          # миграции: создать/обновить таблицы метаданных в Postgres
superset init                # роли и права по умолчанию
python /app/bootstrap.py     # администратор + подключение к ClickHouse

# Дашборд создаётся через REST API, поэтому серверу нужно сначала запуститься.
# Скрипт работает в фоне (&): ждёт сервер, создаёт дашборд и завершается.
python /app/dashboard.py &

exec /app/docker/entrypoints/run-server.sh
