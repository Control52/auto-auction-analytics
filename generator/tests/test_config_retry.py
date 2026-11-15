from datetime import UTC

import pytest
from pydantic import ValidationError

from auction_gen.config import ClickHouseSettings, GeneratorSettings
from auction_gen.retry import RetryError, RetryPolicy


def test_environment_and_utc(monkeypatch):
    monkeypatch.setenv("GENERATOR_BATCH_SIZE", "123")
    config = GeneratorSettings(_env_file=None, backfill_start="2026-01-01T09:15:10+09:00")
    assert config.batch_size == 123
    assert config.backfill_start.hour == 0 and config.backfill_start.minute == 15
    assert config.backfill_start.second == 0 and config.backfill_start.tzinfo == UTC


def test_config_rejects_invalid_limits_and_identifier():
    for options in ({"lots_at_peak": 0}, {"batch_size": 0}, {"anomaly_probability": 2}):
        with pytest.raises(ValidationError):
            GeneratorSettings(_env_file=None, **options)
    with pytest.raises(ValidationError):
        ClickHouseSettings(_env_file=None, database="auctions; DROP TABLE x")


def test_retry_delays_and_final_error():
    waits, calls = [], []

    def fail():
        calls.append(1)
        raise OSError("offline")

    retry = RetryPolicy(4, 1, 3, jitter=0, sleep=waits.append)
    with pytest.raises(RetryError):
        retry.execute(fail)
    assert len(calls) == 4 and waits == [1, 2, 3]
    assert retry.execute(lambda: 42) == 42


def test_jitter_never_exceeds_cap():
    retry = RetryPolicy(5, 30, 30)
    assert all(0 <= retry._delay(5) <= 30 for _ in range(100))
