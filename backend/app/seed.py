"""Safe, additive seeding and deliberately guarded demo reset."""
import json
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.engine import Engine
from app.config import Settings, STORES
from app.db import assert_identity
from app.health import readiness, REQUIRED_TABLES
from app.risk_store import backfill_active

CATALOG = (
    {"sku": "PHONE-01", "name": "Demo smartphone", "price_minor": 1500000, "quantity": 24},
    {"sku": "LAPTOP-01", "name": "Demo laptop", "price_minor": 5500000, "quantity": 12},
    {"sku": "HEADSET-01", "name": "Demo headset", "price_minor": 249900, "quantity": 40},
)
DEMO_ACTORS = (("demo-c001", "customer"), ("demo-operator", "operator"), ("demo-admin", "admin"),
               ("demo-reviewer", "admin"), ("demo-auditor", "auditor"))
POLICY = {
    "currency": "INR", "amount_threshold_minor": 1500000, "sla_ms": 10000,
    "max_retries": 3, "allow_compensation": True, "prediction_horizon_s": 30,
    "risk_weights": {"amount": 0.25, "sla": 0.20, "impact": 0.25, "dependency": 0.15, "uncertainty": 0.15},
    "plan_weights": {"time": 0.35, "cost": 0.30, "disruption": 0.20, "failure": 0.15},
}
RESET_TOKEN = "RESET-DATAAFTERLIFE"


def require_demo(settings: Settings) -> None:
    if not settings.demo_mode:
        raise RuntimeError("This operation requires DEMO_MODE=true.")
    if set(settings.stores) != set(STORES):
        raise RuntimeError("Expected exactly four demo databases.")
    for name, store in settings.stores.items():
        if store.host not in ("localhost", "127.0.0.1", "::1") or store.name != name:
            raise RuntimeError("Only named local demo databases are allowed.")
        if not store.password:
            raise RuntimeError(f"Missing generated password for {name}.")
    if len({store.password for store in settings.stores.values()}) != len(STORES):
        raise RuntimeError("Generate a distinct password for each store.")


def require_ready(settings: Settings, engines: dict[str, Engine]) -> None:
    require_demo(settings)
    if not readiness(settings, engines)["ready"]:
        raise RuntimeError("All four stores must be reachable and migrated. Run health for details.")


def seed(settings: Settings, engines: dict[str, Engine]) -> None:
    """INSERT-only seed: re-running never restores consumed inventory."""
    require_ready(settings, engines)
    with engines["order"].begin() as conn:
        assert_identity(conn, settings.stores["order"])
        for product in CATALOG:
            conn.execute(text(
                "INSERT INTO products (sku,name,price_minor) VALUES (:sku,:name,:price_minor) "
                "ON CONFLICT (sku) DO NOTHING"
            ), product)
    with engines["inventory"].begin() as conn:
        assert_identity(conn, settings.stores["inventory"])
        for product in CATALOG:
            conn.execute(text(
                "INSERT INTO stock (sku,available,initial_total) VALUES (:sku,:quantity,:quantity) "
                "ON CONFLICT (sku) DO NOTHING"
            ), product)
    with engines["control"].begin() as conn:
        assert_identity(conn, settings.stores["control"])
        conn.execute(text(
            "INSERT INTO policies (policy_version,settings) VALUES ('v1',CAST(:settings AS jsonb)) "
            "ON CONFLICT (policy_version) DO NOTHING"
        ), {"settings": json.dumps(POLICY)})
        conn.execute(text(
            "INSERT INTO active_policy (singleton,policy_version) VALUES (1,'v1') "
            "ON CONFLICT (singleton) DO NOTHING"
        ))
        backfill_active(conn)
        for actor, role in DEMO_ACTORS:
            conn.execute(text(
                "INSERT INTO demo_actors (actor_id,role) VALUES (:actor,:role) ON CONFLICT (actor_id) DO NOTHING"
            ), {"actor": actor, "role": role})
        conn.execute(text(
            "INSERT INTO audit_log (audit_id,actor,action,subject_id,policy_version) "
            "VALUES (:id,'local-cli','SEED','foundation','v1')"
        ), {"id": uuid4()})


def reset(settings: Settings, engines: dict[str, Engine], confirmation: str) -> None:
    """Explicitly destructive for local demo data only; stop API/worker first."""
    if confirmation != RESET_TOKEN:
        raise RuntimeError(f"Reset requires --confirm {RESET_TOKEN}.")
    require_ready(settings, engines)
    # Verify every identity before touching any store.
    for name, engine in engines.items():
        with engine.connect() as conn:
            assert_identity(conn, settings.stores[name])
            if name == "control" and conn.execute(text(
                "SELECT count(*) FROM jobs WHERE status = 'RUNNING'"
            )).scalar_one():
                raise RuntimeError("A recovery job is running. Stop workers before reset.")
    # Separate stores cannot share an atomic transaction. Re-run reset if interrupted.
    # Explicit allow-listed identifiers only, no CASCADE into unrelated tables.
    for name in STORES:
        tables = ", ".join(sorted(REQUIRED_TABLES[name]))
        with engines[name].begin() as conn:
            assert_identity(conn, settings.stores[name])
            conn.execute(text(f"TRUNCATE TABLE {tables}"))
    seed(settings, engines)
