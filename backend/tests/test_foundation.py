from io import StringIO
from unittest.mock import MagicMock
from alembic import command
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import OperationalError
from app.config import load_settings, STORES
from app.health import REQUIRED_TABLES, probe
from app.main import create_app
from app.migrate import migration_config
from app.seed import require_demo, reset, POLICY


@pytest.fixture
def demo_settings():
    return load_settings({
        "DEMO_MODE": "true", "DB_HOST": "127.0.0.1",
        **{f"{name.upper()}_DB_PASSWORD": f"test-{name}" for name in STORES},
        **{f"{name.upper()}_DB_PORT": str(55431 + i) for i, name in enumerate(STORES)},
    })


def test_isolated_credentials_and_ports(demo_settings):
    require_demo(demo_settings)
    stores = list(demo_settings.stores.values())
    assert len({s.database for s in stores}) == 4
    assert len({s.user for s in stores}) == 4
    assert len({s.port for s in stores}) == 4
    assert len({s.password for s in stores}) == 4
    assert all(s.password not in str(s.url) for s in stores)


def test_reject_remote_host():
    with pytest.raises(ValueError, match="loopback"):
        load_settings({"DB_HOST": "production.example"})


def test_reject_port_collision():
    with pytest.raises(ValueError, match="different local port"):
        load_settings({"ORDER_DB_PORT": "55431", "INVENTORY_DB_PORT": "55431"})


def test_reset_requires_explicit_token(demo_settings):
    with pytest.raises(RuntimeError, match="Reset requires"):
        reset(demo_settings, {}, "")


def test_non_demo_mode_blocks_mutation(demo_settings):
    from dataclasses import replace
    with pytest.raises(RuntimeError, match="DEMO_MODE"):
        require_demo(replace(demo_settings, demo_mode=False))


def test_duplicate_passwords_block_mutation(demo_settings):
    from dataclasses import replace
    same = {n: replace(s, password="same") for n, s in demo_settings.stores.items()}
    with pytest.raises(RuntimeError, match="distinct password"):
        require_demo(replace(demo_settings, stores=same))


@pytest.mark.parametrize("name", STORES)
def test_migration_has_independent_head_and_renders_all_tables(demo_settings, name):
    store = demo_settings.stores[name]
    cfg = migration_config(store)
    assert ScriptDirectory.from_config(cfg).get_current_head() == store.revision
    output = StringIO()
    cfg.output_buffer = output
    command.upgrade(cfg, "head", sql=True)
    sql = output.getvalue()
    for table in REQUIRED_TABLES[name]:
        assert f"CREATE TABLE {table} (" in sql
    foreign_tables = set.union(*(tables for key, tables in REQUIRED_TABLES.items() if key != name))
    for table in foreign_tables - REQUIRED_TABLES[name]:
        assert f"CREATE TABLE {table} (" not in sql
    assert store.revision in sql
    assert "BEGIN;" in sql and "COMMIT;" in sql
    assert store.password not in sql


def test_probe_reports_unreachable_redacts_secret(demo_settings):
    engine = MagicMock()
    engine.connect.side_effect = OperationalError("query", {}, Exception("secret"))
    result = probe(demo_settings.stores["payment"], engine)
    assert result["status"] == "unavailable"
    assert not result["reachable"]
    assert "secret" not in str(result)


def fake_connection(store, tables, revision):
    engine = MagicMock()
    conn = engine.connect.return_value.__enter__.return_value

    def execute(sql):
        result = MagicMock()
        query = str(sql)
        if query == "SELECT 1":
            result.scalar_one.return_value = 1
        elif "current_database()" in query:
            result.one.return_value = (store.database, store.user)
        elif "pg_tables" in query:
            result.scalars.return_value = iter(tables)
        elif "alembic_version" in query:
            result.scalar_one_or_none.return_value = revision
        else:
            raise AssertionError(query)
        return result

    conn.execute.side_effect = execute
    return engine


def test_probe_requires_revision_and_tables(demo_settings):
    store = demo_settings.stores["order"]
    tables = REQUIRED_TABLES["order"] | {"alembic_version"}
    engine = fake_connection(store, tables - {"orders"}, store.revision)
    result = probe(store, engine)
    assert result["reachable"]
    assert result["status"] == "migration_required"
    assert result["missing_tables"] == ["orders"]
    assert probe(store, fake_connection(store, tables, "wrong"))["status"] == "migration_required"
    assert probe(store, fake_connection(store, tables, store.revision))["status"] == "ready"


def test_health_api_distinguishes_live_ready_and_degraded(demo_settings):
    engines = {name: fake_connection(store, REQUIRED_TABLES[name] | {"alembic_version"}, store.revision)
               for name, store in demo_settings.stores.items()}
    with TestClient(create_app(demo_settings, engines)) as client:
        assert client.get("/health/live").json()["status"] == "alive"
        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["ready_count"] == 4
        engines["payment"].connect.side_effect = OperationalError("query", {}, Exception("secret"))
        degraded = client.get("/api/v1/health")
        assert degraded.status_code == 503
        assert degraded.json()["ready_count"] == 3
        assert client.get("/health/live").status_code == 200
        assert client.get("/docs").status_code == 200


def test_seed_policy_weights():
    assert sum(POLICY["risk_weights"].values()) == pytest.approx(1)
    assert sum(POLICY["plan_weights"].values()) == pytest.approx(1)
    assert POLICY["max_retries"] == 3
