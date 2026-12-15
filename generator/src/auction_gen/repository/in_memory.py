"""Хранилище в памяти: для тестов и запуска без ClickHouse."""

from datetime import datetime

from auction_gen.generation.catalog import Catalog
from auction_gen.models import Auction, CarModel, Grade, LotSale


class InMemoryRepository:
    def __init__(self) -> None:
        self.auctions: list[Auction] = []
        self.models: list[CarModel] = []
        self.grades: list[Grade] = []
        # словарь по lot_sale_id: повторная вставка той же пачки не создаёт дублей,
        # так же как дедупликация пачек в ClickHouse
        self._lots: dict[object, LotSale] = {}

    @property
    def lots(self) -> list[LotSale]:
        return list(self._lots.values())

    def replace_catalog(self, catalog: Catalog) -> None:
        self.auctions = list(catalog.auctions)
        self.models = list(catalog.models)
        self.grades = list(catalog.grades)

    def insert_lots(self, lots: list[LotSale]) -> None:
        self._lots.update((lot.lot_sale_id, lot) for lot in lots)

    def last_event_ts(self) -> datetime | None:
        return max((lot.event_ts for lot in self._lots.values()), default=None)

    def close(self) -> None:
        pass
