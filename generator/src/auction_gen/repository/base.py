from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from auction_gen.generation.catalog import Catalog
from auction_gen.models import LotSale


@dataclass(frozen=True)
class Checkpoint:
    next_ts: datetime
    fingerprint: str


class Repository(Protocol):
    def ensure_schema(self) -> None: ...
    def upsert_catalog(self, catalog: Catalog) -> None: ...
    def insert_lots(self, lots: list[LotSale]) -> None: ...
    def checkpoint(self) -> Checkpoint | None: ...
    def save_checkpoint(self, value: Checkpoint) -> None: ...
    def close(self) -> None: ...
