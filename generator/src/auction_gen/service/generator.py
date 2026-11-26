"""Сервис генерации: основной цикл «пачка → запись в базу».

Две фазы:
- backfill — догоняем историю от backfill_start до текущей минуты;
- realtime — дальше пишем новые лоты по мере хода реального времени.
После перезапуска продолжаем с последнего записанного в базу лота.
"""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from auction_gen.config import Settings
from auction_gen.control import GeneratorStatus
from auction_gen.generation.catalog import Catalog
from auction_gen.generation.lots import LotGenerator
from auction_gen.models import LotSale
from auction_gen.repository.base import Repository
from auction_gen.retry import RetryPolicy

logger = logging.getLogger(__name__)
STEP = timedelta(minutes=1)  # шаг моделирования: одна минута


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

    def _initialize(self) -> datetime:
        """Записать справочники и понять, с какой минуты продолжать генерацию."""
        self.retry.execute(lambda: self.repository.replace_catalog(self.catalog))
        last = self.retry.execute(self.repository.last_event_ts)
        start = self.settings.generator.backfill_start
        if last is None or last < start:
            return start
        # продолжаем со следующей минуты после последнего записанного лота
        return last.replace(second=0, microsecond=0) + STEP

    def _store(self, batch: list[LotSale]) -> None:
        # Если вставка упала по таймауту, но на самом деле дошла, retry пришлёт
        # ту же пачку ещё раз — ClickHouse узнает её и не запишет дубль.
        self.retry.execute(lambda: self.repository.insert_lots(batch))
        logger.info("Записано лотов: %d, последняя минута %s", len(batch), batch[-1].event_ts)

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
                # Копим минуты в одну пачку, пока не наберём batch_size строк.
                # Минуту не делим: если в ней больше batch_size лотов, пачка будет больше.
                while current <= cutoff and not self.stop_event.is_set():
                    batch.extend(self.generator.generate_batch(current))
                    current += STEP
                    if len(batch) >= self.status.batch_size:
                        break
                if batch:
                    self._store(batch)
                    self._status(mode, current - STEP, now)
                if once:
                    return
        except Exception:
            self.status.update(
                mode="error", current_timestamp=current or self.clock(), progress_pct=0
            )
            logger.exception("Генератор остановлен из-за ошибки")
            raise
        finally:
            if self.stop_event.is_set():
                self.status.update(
                    mode="stopped", current_timestamp=current or self.clock(), progress_pct=0
                )
            self.repository.close()
