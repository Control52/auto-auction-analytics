"""Сервис генерации: основной цикл «пачка → запись в базу».

Две фазы:
- backfill — догоняем историю: целые минуты от начала до текущей минуты,
  копим их в пачки по batch_size строк;
- realtime — дальше раз в interval_seconds пишем лоты, «случившиеся» за эти секунды.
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
STEP = timedelta(minutes=1)  # шаг догрузки истории: одна минута


def floor_minute(at: datetime) -> datetime:
    """Отбросить секунды: 12:34:56 → 12:34:00."""
    return at.replace(second=0, microsecond=0)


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
        self._history_start = self._now()  # уточняется в _initialize
        # дробная часть ожидаемого числа лотов, которая переходит в следующую пачку
        self._carry = 0.0

    def _now(self) -> datetime:
        return self.clock().astimezone(UTC)

    def _initialize(self) -> datetime:
        """Записать справочники и понять, с какой минуты продолжать генерацию."""
        self.retry.execute(lambda: self.repository.replace_catalog(self.catalog))
        last = self.retry.execute(self.repository.last_event_ts)
        days = self.settings.generator.backfill_days
        self._history_start = floor_minute(self._now() - timedelta(days=days))
        if last is None or last < self._history_start:
            return self._history_start
        # продолжаем со следующей минуты после последнего записанного лота
        return floor_minute(last) + STEP

    def _store(self, batch: list[LotSale]) -> None:
        # Если вставка упала по таймауту, но на самом деле дошла, retry пришлёт
        # ту же пачку ещё раз — ClickHouse узнает её и не запишет дубль.
        self.retry.execute(lambda: self.repository.insert_lots(batch))
        logger.info("Записано лотов: %d, время последнего %s", len(batch), batch[-1].event_ts)

    def _status(self, mode: str, current: datetime) -> None:
        span = max((self._now() - self._history_start).total_seconds(), 1)
        progress = min(100, max(0, (current - self._history_start).total_seconds() / span * 100))
        self.status.update(mode=mode, current_timestamp=current, progress_pct=progress)

    def run_once(self) -> None:
        """Одна пачка и выход (для демонстрации)."""
        self._run(once=True)

    def run(self) -> None:
        self._run(once=False)

    def _backfill(self, current: datetime, once: bool) -> datetime:
        """Генерировать целые минуты, пока не дойдём до текущей. Возвращает, где остановились."""
        while current < floor_minute(self._now()) and not self.stop_event.is_set():
            batch: list[LotSale] = []
            # копим минуты в одну пачку, пока не наберём batch_size строк
            while current < floor_minute(self._now()) and len(batch) < self.status.batch_size:
                batch.extend(self.generator.generate_batch(current))
                current += STEP
            self._store(batch)
            self._status("backfill", current)
            if once:
                break
        return current

    def _realtime_tick(self, since: datetime) -> datetime:
        """Записать лоты, которые «случились» с момента since до сейчас."""
        now = self._now()
        seconds = max(0.0, (now - since).total_seconds())
        # Ожидаемое число лотов обычно дробное (например, 1.7). Целую часть пишем сейчас,
        # дробную копим: так в среднем выходит ровно столько лотов, сколько нужно.
        self._carry += self.generator.expected_lots(now, seconds)
        count = int(self._carry)
        self._carry -= count
        batch = self.generator.generate_lots(now.replace(microsecond=0), count)
        if batch:
            self._store(batch)
        self._status("realtime", now)
        return now

    def _run(self, once: bool) -> None:
        current: datetime | None = None
        try:
            current = self._initialize()
            current = self._backfill(current, once)
            if once and current < floor_minute(self._now()):
                return  # одна пачка истории уже записана
            # реальное время: отсчитываем от конца истории (но не из будущего)
            since = min(current, self._now())
            while not self.stop_event.is_set():
                since = self._realtime_tick(since)
                if once:
                    return
                self.stop_event.wait(self.settings.generator.interval_seconds)
        except Exception:
            self.status.update(mode="error", current_timestamp=self._now(), progress_pct=0)
            logger.exception("Генератор остановлен из-за ошибки")
            raise
        finally:
            if self.stop_event.is_set():
                self.status.update(mode="stopped", current_timestamp=self._now(), progress_pct=0)
                logger.info("Генератор остановлен")
            self.repository.close()
