"""Probe evidence, not fabricated status. All failures redact DB credentials."""
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from app.config import Settings, StoreConfig
from app.db import assert_identity

REQUIRED_TABLES = {
    "order": {"products", "orders", "order_items", "command_receipts", "outbox", "saga_fences"},
    "inventory": {"stock", "reservations", "command_receipts", "outbox", "saga_fences"},
    "payment": {"payments", "ledger", "command_receipts", "outbox", "saga_fences"},
    "control": {"sagas", "saga_steps", "step_attempts", "incidents", "recovery_plans",
                "recovery_actions", "jobs", "events", "predictions", "policies",
                "audit_log", "experiment_runs", "experiment_results", "demo_actors", "faults",
                "active_policy", "incident_assessments", "recovery_simulations", "recovery_runs", "recovery_attempts", "telemetry_probes", "recovery_requests"},
}


def probe(store: StoreConfig, engine: Engine) -> dict:
    started = perf_counter()
    details = dict(store=store.name, database=store.database, expected_revision=store.revision,
                   revision=None, reachable=False, status="unavailable", missing_tables=None)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1")).scalar_one()
            details["reachable"] = True
            assert_identity(conn, store)
            tables = set(conn.execute(text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            )).scalars())
            details["missing_tables"] = sorted(REQUIRED_TABLES[store.name] - tables)
            if "alembic_version" in tables:
                details["revision"] = conn.execute(text(
                    "SELECT version_num FROM alembic_version"
                )).scalar_one_or_none()
            details["status"] = ("ready" if details["revision"] == store.revision
                                 and not details["missing_tables"] else "migration_required")
    except (SQLAlchemyError, RuntimeError):
        details["status"] = "unavailable" if not details["reachable"] else "validation_failed"
    details["latency_ms"] = round((perf_counter() - started) * 1000, 2)
    return details


def readiness(settings: Settings, engines: dict[str, Engine]) -> dict:
    # Concurrent probes prevent one unavailable service blocking all others in sequence.
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(probe, config, engines[name])
                   for name, config in settings.stores.items()]
        stores = [future.result() for future in futures]
    ready = all(store["status"] == "ready" for store in stores)
    return {"status": "ready" if ready else "degraded",
            "ready": ready, "ready_count": sum(s["status"] == "ready" for s in stores),
            "total_stores": len(stores), "stores": stores}


