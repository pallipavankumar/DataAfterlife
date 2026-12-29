"""Explicit, independent configuration for the four demo stores."""
from pathlib import Path
import os
from dataclasses import dataclass, field
from dotenv import dotenv_values
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[2]
STORES = ("order", "inventory", "payment", "control")
DEFAULT_PORTS = dict(zip(STORES, (55431, 55432, 55433, 55434), strict=True))


@dataclass(frozen=True)
class StoreConfig:
    name: str
    host: str
    port: int
    password: str = field(repr=False)

    @property
    def database(self) -> str:
        return f"dataafterlife_{self.name}"

    @property
    def user(self) -> str:
        return f"da_{self.name}"

    @property
    def revision(self) -> str:
        return "control_0007" if self.name == "control" else f"{self.name}_0002"

    @property
    def url(self) -> URL:
        return URL.create("postgresql+psycopg2", username=self.user,
                          password=self.password, host=self.host,
                          port=self.port, database=self.database)


@dataclass(frozen=True)
class Settings:
    demo_mode: bool
    stores: dict[str, StoreConfig]
    admin_token: str = field(default="", repr=False)
    role_tokens: dict[str, str] = field(default_factory=dict, repr=False)


def load_settings(overrides: dict[str, str] | None = None) -> Settings:
    env = {**dotenv_values(ROOT / ".env"), **os.environ, **(overrides or {})}
    host = env.get("DB_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Only loopback database hosts are permitted in this prototype.")
    stores = {}
    for name in STORES:
        key = name.upper()
        port = int(env.get(f"{key}_DB_PORT", DEFAULT_PORTS[name]))
        if not 1 <= port <= 65535:
            raise ValueError(f"Invalid port for the {name} database.")
        stores[name] = StoreConfig(name, host, port, env.get(f"{key}_DB_PASSWORD") or "")
    if len({store.port for store in stores.values()}) != len(STORES):
        raise ValueError("Each store must use a different local port.")
    return Settings(str(env.get("DEMO_MODE", "false")).lower() == "true", stores,
                    env.get("DEMO_ADMIN_TOKEN") or "",
                    {name: env.get(f"DEMO_{name.upper()}_TOKEN") or ""
                     for name in ("reviewer", "operator", "auditor")})


