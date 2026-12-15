"""Composition root and command-line entry point."""

import argparse
import logging
import random
import signal
import threading
from collections.abc import Sequence

from auction_gen.config import get_settings
from auction_gen.control import ControlServer, GeneratorStatus
from auction_gen.generation.anomalies import AnomalyPolicy
from auction_gen.generation.catalog import Catalog
from auction_gen.generation.lots import LotGenerator
from auction_gen.repository.base import Repository
from auction_gen.repository.in_memory import InMemoryRepository
from auction_gen.retry import RetryPolicy
from auction_gen.service.generator import GeneratorService


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Поток результатов автоаукционов")
    parser.add_argument("--repository", choices=("in-memory", "clickhouse"), default="in-memory")
    parser.add_argument("--once", action="store_true", help="Записать одну пачку и выйти")
    args = parser.parse_args(argv)
    settings = get_settings()
    g = settings.generator
    logging.basicConfig(
        level=g.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    stop = threading.Event()
    old_handlers = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        old_handlers[sig] = signal.signal(sig, lambda *_: stop.set())
    catalog = Catalog()
    rng = random.Random(g.seed)
    generator = LotGenerator(
        catalog, AnomalyPolicy(g.anomaly_probability, rng), rng, g.lots_at_peak
    )
    repository: Repository
    if args.repository == "clickhouse":
        from auction_gen.repository.clickhouse import ClickHouseRepository

        repository = ClickHouseRepository(settings.clickhouse)
    else:
        repository = InMemoryRepository()
    status = GeneratorStatus(g.batch_size)
    retry = RetryPolicy(
        g.retry_max_attempts,
        g.retry_base_delay_seconds,
        g.retry_max_delay_seconds,
        g.retry_backoff_factor,
        sleep=stop.wait,
    )
    service = GeneratorService(settings, catalog, generator, repository, retry, stop, status)
    control = None
    try:
        if g.control_port:
            control = ControlServer(status, g.control_host, g.control_port, stop_event=stop).start()
        if args.once:
            service.run_once()
        else:
            service.run()
        return 0
    except Exception:
        logging.getLogger(__name__).exception("Application failed")
        return 1
    finally:
        if control:
            control.stop()
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
