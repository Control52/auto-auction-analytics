import random
import threading
from datetime import UTC, datetime

import pytest

from auction_gen.config import ClickHouseSettings, GeneratorSettings, Settings
from auction_gen.control import GeneratorStatus
from auction_gen.generation.anomalies import AnomalyPolicy
from auction_gen.generation.catalog import Catalog
from auction_gen.generation.lots import LotGenerator
from auction_gen.repository.in_memory import InMemoryRepository
from auction_gen.retry import RetryPolicy
from auction_gen.service.generator import GeneratorService


@pytest.fixture
def at():
    return datetime(2026, 11, 16, 3, 0, tzinfo=UTC)


@pytest.fixture
def make_service(at):
    def make(repo=None, now=None, start=None, batch_size=100, seed=42, stop=None):
        catalog = Catalog()
        rng = random.Random(seed)
        generator = LotGenerator(catalog, AnomalyPolicy(0.02, rng), rng, 100)
        settings = Settings(
            GeneratorSettings(
                _env_file=None, backfill_start=start or at, batch_size=batch_size, seed=seed
            ),
            ClickHouseSettings(_env_file=None),
        )
        return GeneratorService(
            settings,
            catalog,
            generator,
            repo or InMemoryRepository(),
            RetryPolicy(2, 0, 0, sleep=lambda _: None),
            stop or threading.Event(),
            GeneratorStatus(batch_size),
            clock=lambda: now or at,
        )

    return make
