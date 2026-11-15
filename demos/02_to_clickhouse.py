"""Инициализация схемы и одна пачка истории в ClickHouse."""

from auction_gen.cli import main

raise SystemExit(main(["--once", "--repository", "clickhouse"]))
