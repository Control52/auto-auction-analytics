"""Minute-based auction simulation, buffered inserts and durable replay checkpoints."""

import hashlib
import json
import logging
import threading
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from auction_gen.config import Settings
from auction_gen.control import GeneratorStatus
from auction_gen.generation.catalog import Catalog
from auction_gen.generation.lots import LotGenerator
from auction_gen.models import LotSale
from auction_gen.repository.base import Checkpoint, Repository
from auction_gen.retry import RetryPolicy

logger = logging.getLogger(__name__)
STEP = timedelta(minutes=1)


class GeneratorService:
    def __init__(
        self,
        settings: Settings,
        catalog: Catalog,
        generator: LotGenerator,
        repository: Repository,
        retry: RetryPolicy,
        stop_event: threading.Event,
        status: GeneratorStatus,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.catalog = catalog
        self.generator = generator
        self.repository = repository
        self.retry = retry
        self.stop_event = stop_event
        self.status = status
        self.clock = clock or (lambda: datetime.now(UTC))
        # Buffer size and wait interval do not affect generated data.
        payload = {
            "version": 1,
            "seed": settings.generator.seed,
            "lots_at_peak": settings.generator.lots_at_peak,
            "anomaly_probability": settings.generator.anomaly_probability,
            "catalog": {
                key: [asdict(x) for x in getattr(catalog, key)]
                for key in ("auctions", "models", "grades")
            },
        }
        self.fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def _initialize(self) -> datetime:
        self.retry.execute(self.repository.ensure_schema)
        checkpoint = self.retry.execute(self.repository.checkpoint)
        if checkpoint and checkpoint.fingerprint != self.fingerprint:
            raise ValueError("Generation parameters changed; use a new ClickHouse database")
        if checkpoint is None:
            checkpoint = Checkpoint(self.settings.generator.backfill_start, self.fingerprint)
            self.retry.execute(lambda: self.repository.save_checkpoint(checkpoint))
        self.retry.execute(lambda: self.repository.upsert_catalog(self.catalog))
        return checkpoint.next_ts

    def _store(self, batch: list[LotSale], next_ts: datetime) -> None:
        # Commit progress only after the complete insert succeeds. If it fails or the
        # process dies, deterministic replay + FINAL reads make the retry idempotent.
        self.retry.execute(lambda: self.repository.insert_lots(batch))
        checkpoint = Checkpoint(next_ts, self.fingerprint)
        self.retry.execute(lambda: self.repository.save_checkpoint(checkpoint))
        logger.info("Stored %d lots; next minute %s", len(batch), next_ts.isoformat())

    def _status(self, mode: str, current: datetime, now: datetime) -> None:
        start = self.settings.generator.backfill_start
        span = max((now - start).total_seconds(), 1)
        progress = min(100, max(0, (current - start).total_seconds() / span * 100))
        self.status.update(mode=mode, current_timestamp=current, progress_pct=progress)

    def run_once(self) -> None:
        self._run(once=True)

    def run(self) -> None:
        self._run(once=False)

    def _run(self, once: bool) -> None:
        current: datetime | None = None
        try:
            current = self._initialize()
            while not self.stop_event.is_set():
                now = self.clock().astimezone(UTC)
                cutoff = now.replace(second=0, microsecond=0)
                if current > cutoff:
                    self._status("realtime", current - STEP, now)
                    if once:
                        return
                    self.stop_event.wait(
                        min(
                            self.settings.generator.interval_seconds,
                            max(0.01, (current - now).total_seconds()),
                        )
                    )
                    continue
                mode = "backfill" if current < cutoff else "realtime"
                batch: list[LotSale] = []
                # A minute is never split. batch_size is an insert target, not a
                # change in auction volume; a single minute may exceed the target.
                while current <= cutoff and not self.stop_event.is_set():
                    batch.extend(self.generator.generate_batch(current))
                    current += STEP
                    if len(batch) >= self.status.batch_size:
                        break
                if batch:
                    self._store(batch, current)
                    self._status(mode, current - STEP, now)
                if once:
                    return
        except Exception:
            self.status.update(
                mode="error", current_timestamp=current or self.clock(), progress_pct=0
            )
            logger.exception("Generator failed")
            raise
        finally:
            if self.stop_event.is_set():
                self.status.update(
                    mode="stopped", current_timestamp=current or self.clock(), progress_pct=0
                )
            self.repository.close()
