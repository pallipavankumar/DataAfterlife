"""Connections are never shared across service ownership boundaries."""
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, Connection
from app.config import Settings, StoreConfig


def make_engines(settings: Settings) -> dict[str, Engine]:
    return {
        name: create_engine(store.url, pool_pre_ping=True, pool_size=3,
                            max_overflow=2, connect_args={"connect_timeout": 2,
                                                           "options": "-c statement_timeout=3000 -c timezone=UTC"})
        for name, store in settings.stores.items()
    }


def assert_identity(conn: Connection, store: StoreConfig) -> None:
    db, user = conn.execute(text("SELECT current_database(), current_user")).one()
    if (db, user) != (store.database, store.user):
        raise RuntimeError(f"Unexpected database identity for {store.name}.")


def dispose_engines(engines: dict[str, Engine]) -> None:
    for engine in engines.values():
        engine.dispose()
