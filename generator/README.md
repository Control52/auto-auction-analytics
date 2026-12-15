# auction-generator

Генератор потока результатов торгов на автоаукционах. Описание проекта, запуск
и настройки — в [корневом README](../README.md).

Запуск без Docker (из корня репозитория, Python 3.13, нужен запущенный ClickHouse):

```bash
uv sync --project generator
uv run --project generator auction-generator --once                        # одна пачка в память
uv run --project generator auction-generator --repository clickhouse       # поток в ClickHouse
```
