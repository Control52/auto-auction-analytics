"""Idempotent setup through Superset's ORM and security manager."""

import os
from urllib.parse import quote

from superset import create_app, db, security_manager

app = create_app()
with app.app_context():
    from superset.models.core import Database

    username = os.environ.get("SUPERSET_ADMIN_USER", "admin")
    if security_manager.find_user(username=username) is None:
        user = security_manager.add_user(
            username=username,
            first_name="Auction",
            last_name="Admin",
            email=os.environ.get("SUPERSET_ADMIN_EMAIL", "admin@example.com"),
            role=security_manager.find_role("Admin"),
            password=os.environ["SUPERSET_ADMIN_PASSWORD"],
        )
        if not user:
            raise RuntimeError("Could not create Superset admin")
    connection = db.session.query(Database).filter_by(database_name="Auto auctions").one_or_none()
    if connection is None:
        connection = Database(database_name="Auto auctions", expose_in_sqllab=True)
        db.session.add(connection)
    user = quote(os.environ.get("CLICKHOUSE_USER", "default"), safe="")
    password = quote(os.environ["CLICKHOUSE_PASSWORD"], safe="")
    database = quote(os.environ.get("CLICKHOUSE_DATABASE", "auctions"), safe="")
    connection.sqlalchemy_uri = f"clickhousedb://{user}:{password}@clickhouse:8123/{database}"
    db.session.commit()
    print("Superset admin and ClickHouse connection ready")
