"""Ожидание готовности ClickHouse с ограничением времени."""

import argparse
import time

import clickhouse_connect
from auction_gen.config import get_settings

parser = argparse.ArgumentParser()
parser.add_argument("--timeout", type=float, default=60)
args = parser.parse_args()
settings = get_settings().clickhouse
deadline = time.monotonic() + args.timeout
while True:
    try:
        with clickhouse_connect.get_client(
            host=settings.host,
            port=settings.port,
            username=settings.user,
            password=settings.password,
            connect_timeout=2,
            send_receive_timeout=2,
        ) as client:
            if client.command("SELECT 1") == 1:
                print("ClickHouse ready")
                break
    except Exception as exc:
        if time.monotonic() >= deadline:
            raise SystemExit(f"ClickHouse unavailable: {exc}") from exc
        time.sleep(min(1, max(0, deadline - time.monotonic())))
