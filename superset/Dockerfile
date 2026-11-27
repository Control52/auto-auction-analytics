FROM apache/superset:5.0.0
USER root
# драйверы: clickhouse-connect — к ClickHouse, psycopg2 — к Postgres с метаданными
RUN uv pip install --python /app/.venv/bin/python "clickhouse-connect>=0.8,<1" "psycopg2-binary>=2.9,<3"
COPY --chown=superset:superset superset_config.py /app/pythonpath/superset_config.py
COPY --chown=superset:superset bootstrap.py /app/bootstrap.py
COPY --chown=superset:superset dashboard.py /app/dashboard.py
COPY --chmod=755 --chown=superset:superset entrypoint.sh /app/auction-entrypoint.sh
USER superset
ENTRYPOINT ["/app/auction-entrypoint.sh"]
