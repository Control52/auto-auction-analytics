"""Validated environment settings; .env is resolved from the project root."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class ClickHouseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLICKHOUSE_", env_file=ENV_FILE, extra="ignore")
    host: str = "localhost"
    port: int = Field(default=8123, ge=1, le=65535)
    database: str = "auctions"
    user: str = "default"
    password: str = ""

    @field_validator("database")
    @classmethod
    def valid_database(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
            raise ValueError("database must be a SQL identifier")
        return value


class GeneratorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GENERATOR_", env_file=ENV_FILE, extra="ignore")
    interval_seconds: float = Field(default=1.0, gt=0)
    lots_at_peak: int = Field(default=100, ge=1, le=100000)
    batch_size: int = Field(default=1000, ge=1, le=1000000)
    backfill_start: datetime = datetime(2026, 1, 1, tzinfo=UTC)
    seed: int = 42
    anomaly_probability: float = Field(default=0.02, ge=0, le=1)
    log_level: str = "INFO"
    retry_max_attempts: int = Field(default=5, ge=1)
    retry_base_delay_seconds: float = Field(default=0.5, ge=0)
    retry_max_delay_seconds: float = Field(default=30.0, ge=0)
    retry_backoff_factor: float = Field(default=2.0, ge=1)
    control_host: str = "0.0.0.0"
    control_port: int = Field(default=0, ge=0, le=65535)

    @field_validator("backfill_start")
    @classmethod
    def utc_minute(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).replace(second=0, microsecond=0)


@dataclass(frozen=True, slots=True)
class Settings:
    generator: GeneratorSettings
    clickhouse: ClickHouseSettings


def get_settings() -> Settings:
    return Settings(generator=GeneratorSettings(), clickhouse=ClickHouseSettings())
