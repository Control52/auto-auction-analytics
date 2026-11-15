# Auction generator

Генератор синтетических результатов торгов автоаукционов.
Подробная инструкция и конфигурация — в [корневом README](../README.md).

Из корня репозитория:

```bash
uv sync --project generator
uv run --project generator auction-generator --once
uv run --project generator auction-generator --repository clickhouse
```

Python 3.12+. Настройки: `GENERATOR_*` и `CLICKHOUSE_*`, корневой `.env`.
Один шаг моделирования — минута UTC; история продолжается с сохранённого checkpoint.
