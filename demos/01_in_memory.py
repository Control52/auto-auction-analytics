"""Одна воспроизводимая пачка без инфраструктуры."""

import random
from datetime import UTC, datetime

from auction_gen.generation.anomalies import AnomalyPolicy
from auction_gen.generation.catalog import Catalog
from auction_gen.generation.lots import LotGenerator

rng = random.Random(42)
generator = LotGenerator(Catalog(), AnomalyPolicy(0.02, rng), rng, 100)
lots = generator.generate_batch(datetime(2026, 6, 15, 3, 0, tzinfo=UTC))
print(f"Created {len(lots)} lots")
for lot in lots[:3]:
    print(lot)
