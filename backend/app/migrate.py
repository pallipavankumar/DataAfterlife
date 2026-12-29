"""Run separate Alembic revision histories for each independent database."""
from pathlib import Path
from alembic.config import Config
from alembic import command
from app.config import StoreConfig

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def migration_config(store: StoreConfig) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("path_separator", "os")
    cfg.set_main_option("version_locations", str(MIGRATIONS / store.name / "versions"))
    cfg.attributes["store"] = store
    return cfg


def upgrade(store: StoreConfig, offline: bool = False) -> None:
    command.upgrade(migration_config(store), "head", sql=offline)
