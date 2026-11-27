"""Настройки Superset. Файл кладётся в /app/pythonpath, Superset читает его при старте.

Все пароли — из переменных окружения (их передаёт docker compose из .env).
"""

import os

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]  # ключ шифрования сессий и паролей подключений

# Метаданные (пользователи, графики, дашборды) — в отдельном Postgres
SQLALCHEMY_DATABASE_URI = (
    "postgresql+psycopg2://"
    f"{os.environ['SUPERSET_DB_USER']}:{os.environ['SUPERSET_DB_PASSWORD']}"
    f"@{os.environ['SUPERSET_DB_HOST']}:5432/{os.environ['SUPERSET_DB_NAME']}"
)

# Кэш — в отдельном Redis
REDIS_URL = f"redis://{os.environ['SUPERSET_CACHE_HOST']}:6379/0"
CACHE_TIMEOUT_SECONDS = 10  # данные идут потоком: кэш не дольше автообновления дашборда


def redis_cache(prefix: str) -> dict[str, object]:
    return {
        "CACHE_TYPE": "RedisCache",
        "CACHE_REDIS_URL": REDIS_URL,
        "CACHE_DEFAULT_TIMEOUT": CACHE_TIMEOUT_SECONDS,
        "CACHE_KEY_PREFIX": prefix,
    }


CACHE_CONFIG = redis_cache("superset_")  # метаданные дашбордов
DATA_CACHE_CONFIG = redis_cache("superset_data_")  # результаты запросов графиков
FILTER_STATE_CACHE_CONFIG = redis_cache("superset_filter_")  # состояние фильтров дашборда
EXPLORE_FORM_DATA_CACHE_CONFIG = redis_cache("superset_explore_")  # черновики графиков

WTF_CSRF_ENABLED = True
TALISMAN_ENABLED = False  # учебный стенд на localhost, без HTTPS
