"""Порт хранилища: что сервис генерации умеет делать с базой.

Сервис знает только этот интерфейс, а не конкретную базу. Поэтому в тестах
подставляется InMemoryRepository, а в работе — ClickHouseRepository.
Таблицы создаёт не генератор, а init-скрипты ClickHouse (clickhouse/init/*.sql).
"""

from datetime import datetime
from typing import Protocol

from auction_gen.generation.catalog import Catalog
from auction_gen.models import LotSale


class Repository(Protocol):
    def replace_catalog(self, catalog: Catalog) -> None:
        """Перезаписать справочники площадок, моделей и оценок."""
        ...

    def insert_lots(self, lots: list[LotSale]) -> None:
        """Записать пачку лотов одной вставкой."""
        ...

    def last_event_ts(self) -> datetime | None:
        """Время последнего записанного лота (None — база пустая). Отсюда продолжаем."""
        ...

    def close(self) -> None: ...
