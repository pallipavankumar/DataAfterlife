"""Catalog-only discovery for explicitly registered databases. No access to recovery commands."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import sqlite3
import ssl

from dotenv import dotenv_values
from sqlalchemy import URL, create_engine, inspect
from sqlalchemy.pool import NullPool

from app.config import ROOT, STORES

PROFILE_PATH = ROOT / "schema-sources.json"
MAX_TABLES, MAX_COLUMNS, MAX_KEYS = 200, 5000, 2000
LOCAL = {"localhost", "127.0.0.1", "::1"}


class DiscoveryError(Exception):
    """Messages must never include source configuration or database errors."""


def profiles(path=None):
    path = path or PROFILE_PATH
    if not path.exists():
        return {}
    try:
        entries = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(entries, dict) or len(entries) > 24:
            raise ValueError
        for name, cfg in entries.items():
            if name in STORES or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name):
                raise ValueError
            if not isinstance(cfg, dict):
                raise ValueError
            if cfg.get("engine") == "sqlite":
                if set(cfg) != {"engine", "file"} or not isinstance(cfg["file"], str) or not cfg["file"]:
                    raise ValueError
                continue
            if cfg.get("engine") not in {"postgresql", "mysql"}:
                raise ValueError
            if set(cfg) - {"engine","database","schema","user","host","port","password_env","ca_file"}:
                raise ValueError
            if any(not isinstance(cfg.get(k), str) or not cfg[k].strip()
                   for k in ("host", "database", "user", "password_env")):
                raise ValueError
            if not re.fullmatch(r"DA_SOURCE_[A-Z0-9_]+", cfg["password_env"]):
                raise ValueError
            if not re.fullmatch(r"[a-zA-Z0-9_.:-]+", cfg["host"]):
                raise ValueError
            if type(cfg.get("port", 1)) is not int or not 1 <= cfg.get("port", 1) <= 65535:
                raise ValueError
            if cfg["host"] not in LOCAL and not cfg.get("ca_file"):
                raise ValueError
            if any(not isinstance(cfg[k], str) or not cfg[k] for k in ("schema","ca_file") if k in cfg):
                raise ValueError
            if cfg["engine"] == "mysql" and "schema" in cfg:
                raise ValueError
    except (OSError, ValueError, TypeError):
        raise DiscoveryError("Check schema-sources.json against the example profile format.") from None
    return entries


def source_list():
    return ([dict(id=k, engine="postgresql", origin="project") for k in STORES] +
            [dict(id=k, engine=v["engine"], origin="external") for k, v in profiles().items()])


def _bound(tables, keys):
    if (len(tables) > MAX_TABLES or len(keys) > MAX_KEYS or
            sum(len(t["columns"]) for t in tables) > MAX_COLUMNS):
        raise DiscoveryError("Catalog too large. Select a smaller schema (200 tables, 5000 columns, 2000 keys).")


def describe(tables, keys, schema, engine):
    _bound(tables, keys)
    visible = {t["name"] for t in tables}
    for edge in keys:
        edge["external"] = edge["target_schema"] != schema or edge["target"] not in visible
    return dict(format="dataafterlife-schema-v1", schema=schema, engine=engine,
                tables=sorted(tables, key=lambda t: t["name"]),
                edges=sorted(keys, key=lambda k: (k["source"], k["target"], k["columns"])),
                captured_at=datetime.now(timezone.utc).isoformat())


def sqlite_catalog(db):
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("BEGIN")
    names = [r[0] for r in db.execute(
        "SELECT name FROM pragma_table_list WHERE schema='main' AND type='table' "
        "AND substr(name,1,7)<>'sqlite_' ORDER BY name LIMIT 201")]
    tables, keys = [], []
    canonical = {name.lower():name for name in names}
    for name in names:
        cols = db.execute('SELECT name,type,"notnull",pk FROM pragma_table_xinfo(?,?) ORDER BY cid',
                          (name, "main")).fetchall()
        pk = [c[0] for c in sorted(cols, key=lambda c:c[3]) if c[3]]
        tables.append(dict(name=name, primary_key=pk, columns=[
            dict(name=c[0], type=c[1] or "untyped", nullable=not bool(c[2])) for c in cols]))
        _bound(tables, keys)
    primary = {t["name"]: t["primary_key"] for t in tables}
    for name in names:
        groups = defaultdict(list)
        for key_id, target, col, parent in db.execute(
                'SELECT id,"table","from","to" FROM pragma_foreign_key_list(?,?) ORDER BY id,seq',
                (name, "main")):
            groups[key_id].append((target, col, parent))
        for parts in groups.values():
            target = canonical.get(parts[0][0].lower(), parts[0][0])
            target_cols = [r[2] for r in parts]
            if any(c is None for c in target_cols):
                target_cols = primary.get(target, [])
            keys.append(dict(source=name, target=target, target_schema="main",
                             columns=[r[1] for r in parts], target_columns=target_cols))
        _bound(tables, keys)
    return describe(tables, keys, "main", "sqlite")


def sqlite_file(filename):
    path = (ROOT / filename).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
        raise DiscoveryError("Choose a local .sqlite, .sqlite3 or .db file.")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
        return sqlite_catalog(db)


def sql_catalog(engine, kind, schema):
    tables, keys = [], []
    with engine.connect() as conn:
        if kind == "postgresql":
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        else:
            conn.exec_driver_sql("START TRANSACTION READ ONLY")
        inspector = inspect(conn)
        if not inspector.has_schema(schema):
            raise DiscoveryError("Schema unavailable. Check the configured name and catalog privileges.")
        names = inspector.get_table_names(schema=schema)
        if len(names) > MAX_TABLES:
            raise DiscoveryError("Choose a schema with at most 200 visible tables.")
        # Keep schema-qualified PostgreSQL references even when the target is on search_path.
        opts = {"postgresql_ignore_search_path": True} if kind == "postgresql" else {}
        if names:
            columns = inspector.get_multi_columns(schema=schema, filter_names=names)
            pks = inspector.get_multi_pk_constraint(schema=schema, filter_names=names)
            links = inspector.get_multi_foreign_keys(schema=schema, filter_names=names, **opts)
            for name in names:
                key = (schema, name)
                tables.append(dict(name=name, primary_key=pks.get(key, {}).get("constrained_columns") or [],
                                   columns=[dict(name=c["name"], type=str(c["type"]),
                                                 nullable=bool(c["nullable"])) for c in columns[key]]))
                for fk in links.get(key, []):
                    keys.append(dict(source=name, target=fk["referred_table"],
                                     target_schema=fk.get("referred_schema") or schema,
                                     columns=fk["constrained_columns"], target_columns=fk["referred_columns"]))
                _bound(tables, keys)
        conn.rollback()
    return describe(tables, keys, schema, kind)


def _external_engine(cfg):
    password = os.environ.get(cfg["password_env"]) or dotenv_values(ROOT / ".env").get(cfg["password_env"])
    if not password:
        raise DiscoveryError("Missing source password. Set the configured DA_SOURCE_ variable.")
    pg = cfg["engine"] == "postgresql"
    url = URL.create("postgresql+psycopg2" if pg else "mysql+pymysql", username=cfg["user"],
                     host=cfg["host"], port=cfg.get("port", 5432 if pg else 3306),
                     database=cfg["database"], password=password)
    args = {"connect_timeout": 4}
    if pg:
        args["options"] = "-c statement_timeout=6000 -c default_transaction_read_only=on"
    else:
        args.update(read_timeout=6, write_timeout=6, local_infile=False)
    if cfg.get("ca_file"):
        ca = str((ROOT / cfg["ca_file"]).resolve(strict=True))
        if pg:
            args.update(sslmode="verify-full", sslrootcert=ca)
        else:
            args["ssl"] = ssl.create_default_context(cafile=ca)
    try:
        return create_engine(url, connect_args=args, poolclass=NullPool, hide_parameters=True)
    except ModuleNotFoundError:
        raise DiscoveryError("Missing driver. Install the optional MySQL dependencies and restart the API.") from None


def discover(engines, name):
    if name in STORES:
        return sql_catalog(engines[name], "postgresql", "public")
    cfg = profiles().get(name)
    if cfg is None:
        raise DiscoveryError("Source is not registered. Refresh the source list.")
    if cfg["engine"] == "sqlite":
        return sqlite_file(cfg["file"])
    schema = cfg.get("schema", "public") if cfg["engine"] == "postgresql" else cfg["database"]
    engine = _external_engine(cfg)
    try:
        return sql_catalog(engine, cfg["engine"], schema)
    finally:
        engine.dispose()

