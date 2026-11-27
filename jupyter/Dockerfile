# Jupyter для анализа данных. В scipy-notebook уже есть pandas, matplotlib и numpy,
# доставляем только драйвер ClickHouse.
FROM quay.io/jupyter/scipy-notebook:2025-03-14
RUN pip install --no-cache-dir "clickhouse-connect>=0.8,<1"
