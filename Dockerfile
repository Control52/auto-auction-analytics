# Один Dockerfile на два образа: generator (генератор) и ui (панель стенда).
# Сначала ставим только зависимости — этот слой кэшируется и не пересобирается при правке кода.
FROM python:3.13-slim AS dependencies
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PATH="/app/generator/.venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.13.8
COPY generator/pyproject.toml generator/uv.lock generator/README.md /app/generator/
RUN uv sync --project /app/generator --frozen --no-dev --no-install-project

FROM dependencies AS generator
COPY generator/src /app/generator/src
RUN uv sync --project /app/generator --frozen --no-dev --no-editable
CMD ["auction-generator", "--repository", "clickhouse"]

FROM generator AS ui
COPY ui/requirements.txt /app/requirements.txt
RUN uv pip install --python /app/generator/.venv/bin/python -r /app/requirements.txt
COPY ui /app/ui
CMD ["uvicorn", "ui.app:app", "--host", "0.0.0.0", "--port", "8000"]
