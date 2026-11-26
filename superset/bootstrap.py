"""Первичная настройка Superset: администратор и подключение к ClickHouse.

Запускается при каждом старте контейнера (entrypoint.sh) и ничего не ломает
при повторном запуске: что уже есть — не создаётся заново.
"""

import os
from urllib.parse import quote

from superset import create_app, db, security_manager

CONNECTION_NAME = "Auto auctions"  # так подключение называется в интерфейсе Superset

app = create_app()
with app.app_context():
    from superset.models.core import Database

    username = os.environ["SUPERSET_ADMIN_USER"]
    if security_manager.find_user(username=username) is None:
        user = security_manager.add_user(
            username=username,
            first_name="Auction",
            last_name="Admin",
            email=os.environ["SUPERSET_ADMIN_EMAIL"],
            role=security_manager.find_role("Admin"),
            password=os.environ["SUPERSET_ADMIN_PASSWORD"],
        )
        if not user:
            raise RuntimeError("Не удалось создать администратора Superset")

    connection = db.session.query(Database).filter_by(database_name=CONNECTION_NAME).one_or_none()
    if connection is None:
        connection = Database(database_name=CONNECTION_NAME, expose_in_sqllab=True)
        db.session.add(connection)
    # quote: спецсимволы в пароле (@, : и т.п.) не должны ломать адрес подключения
    user = quote(os.environ["CLICKHOUSE_USER"], safe="")
    password = quote(os.environ["CLICKHOUSE_PASSWORD"], safe="")
    host = os.environ["CLICKHOUSE_HOST"]
    port = os.environ["CLICKHOUSE_PORT"]
    database = quote(os.environ["CLICKHOUSE_DATABASE"], safe="")
    connection.sqlalchemy_uri = f"clickhousedb://{user}:{password}@{host}:{port}/{database}"
    db.session.commit()
    print("Superset: администратор и подключение к ClickHouse готовы")
