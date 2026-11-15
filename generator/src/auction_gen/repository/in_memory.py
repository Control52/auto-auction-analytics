from auction_gen.generation.catalog import Catalog
from auction_gen.models import Auction, CarModel, Grade, LotSale
from auction_gen.repository.base import Checkpoint


class InMemoryRepository:
    def __init__(self) -> None:
        self.auctions: list[Auction] = []
        self.models: list[CarModel] = []
        self.grades: list[Grade] = []
        self._lots: dict[object, LotSale] = {}
        self._checkpoint: Checkpoint | None = None

    @property
    def lots(self) -> list[LotSale]:
        return list(self._lots.values())

    def ensure_schema(self) -> None:
        pass

    def upsert_catalog(self, catalog: Catalog) -> None:
        self.auctions = list(catalog.auctions)
        self.models = list(catalog.models)
        self.grades = list(catalog.grades)

    def insert_lots(self, lots: list[LotSale]) -> None:
        self._lots.update((lot.lot_sale_id, lot) for lot in lots)

    def checkpoint(self) -> Checkpoint | None:
        return self._checkpoint

    def save_checkpoint(self, value: Checkpoint) -> None:
        self._checkpoint = value

    def close(self) -> None:
        pass
