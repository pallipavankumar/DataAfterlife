"""Real PostgreSQL tests using one uniquely named, test-only SKU per test.

No reset, no changes to demo SKU stock. Cleanup targets only test saga IDs/SKUs.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.config import load_settings
from app.db import make_engines, dispose_engines
from app.main import create_app
from app.schemas import CheckoutRequest
from app.coordinator import Coordinator, workflow_commands
from app.services.commands import Command, DomainRejected
from app.services.inventory import InventoryService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("DA_INTEGRATION") != "1", reason="Requires four running PostgreSQL stores."),
]


@pytest.fixture
def lab():
    settings = load_settings()
    engines = make_engines(settings)
    sku = "TEST-" + uuid4().hex.upper()
    extra_sagas = []
    try:
        with engines["order"].begin() as conn:
            conn.execute(text("INSERT INTO products (sku,name,price_minor) VALUES (:sku,'Test-only SKU',12345)"),
                         {"sku": sku})
        with engines["inventory"].begin() as conn:
            conn.execute(text("INSERT INTO stock (sku,available,initial_total) VALUES (:sku,1,1)"), {"sku": sku})
        yield settings, engines, sku, extra_sagas
    finally:
        with engines["control"].connect() as conn:
            saga_ids = list(conn.execute(text(
                "SELECT saga_id FROM sagas WHERE request_json->>'sku'=:sku"
            ), {"sku": sku}).scalars()) + extra_sagas
            fault_ids = list(conn.execute(text(
                "SELECT fault_id FROM faults WHERE idempotency_key LIKE :prefix"
            ), {"prefix": sku + "-%"}).scalars())
        for name in ("order", "inventory", "payment", "control"):
            with engines[name].begin() as conn:
                for saga in set(saga_ids):
                    params = {"saga": saga}
                    if name != "control":
                        conn.execute(text("DELETE FROM outbox WHERE saga_id=:saga"), params)
                        conn.execute(text("DELETE FROM command_receipts WHERE saga_id=:saga"), params)
                        conn.execute(text("DELETE FROM saga_fences WHERE saga_id=:saga"), params)
                    if name == "order":
                        conn.execute(text("DELETE FROM order_items WHERE order_id IN (SELECT order_id FROM orders WHERE saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM orders WHERE saga_id=:saga"), params)
                    elif name == "inventory":
                        conn.execute(text("DELETE FROM reservations WHERE saga_id=:saga"), params)
                    elif name == "payment":
                        conn.execute(text("DELETE FROM ledger WHERE payment_id IN (SELECT payment_id FROM payments WHERE saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM payments WHERE saga_id=:saga"), params)
                    else:
                        conn.execute(text("DELETE FROM faults WHERE saga_id=:saga"), params)
                        conn.execute(text("UPDATE jobs SET recovery_run_id=NULL WHERE saga_id=:saga"), params)
                        conn.execute(text("DELETE FROM recovery_attempts WHERE action_id IN (SELECT a.action_id FROM recovery_actions a JOIN recovery_plans p ON p.plan_id=a.plan_id JOIN incidents i ON i.incident_id=p.incident_id WHERE i.saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM audit_log WHERE action IN ('APPROVE_RECOVERY','FINISH_RECOVERY') AND subject_id IN (SELECT CAST(run_id AS text) FROM recovery_runs WHERE saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM audit_log WHERE subject_id IN (SELECT CAST(incident_id AS text) FROM incidents WHERE saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM recovery_runs WHERE saga_id=:saga"), params)
                        conn.execute(text("DELETE FROM jobs WHERE saga_id=:saga"), params)
                        conn.execute(text("DELETE FROM recovery_actions WHERE plan_id IN (SELECT p.plan_id FROM recovery_plans p JOIN incidents i ON i.incident_id=p.incident_id WHERE i.saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM recovery_plans WHERE incident_id IN (SELECT incident_id FROM incidents WHERE saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM recovery_simulations WHERE incident_id IN (SELECT incident_id FROM incidents WHERE saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM incidents WHERE saga_id=:saga"), params)
                        conn.execute(text("DELETE FROM events WHERE saga_id=:saga"), params)
                        conn.execute(text("DELETE FROM step_attempts WHERE step_id IN (SELECT step_id FROM saga_steps WHERE saga_id=:saga)"), params)
                        conn.execute(text("DELETE FROM saga_steps WHERE saga_id=:saga"), params)
                        conn.execute(text("DELETE FROM sagas WHERE saga_id=:saga"), params)
                if name == "order":
                    conn.execute(text("DELETE FROM products WHERE sku=:sku"), {"sku": sku})
                if name == "inventory":
                    conn.execute(text("DELETE FROM stock WHERE sku=:sku"), {"sku": sku})
                if name == "control":
                    for fault_id in fault_ids:
                        conn.execute(text("DELETE FROM audit_log WHERE subject_id=:id AND action='ARM_FAULT'"),
                                     {"id": str(fault_id)})
                    conn.execute(text("DELETE FROM faults WHERE idempotency_key LIKE :prefix"), {"prefix": sku + "-%"})
        dispose_engines(engines)


def request(sku, key=None, qty=1):
    return CheckoutRequest(customer_id="demo-c001", sku=sku, quantity=qty,
                           idempotency_key=key or f"test-{uuid4()}")


def count(engine, table, saga):
    # Internal test identifiers only.
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table} WHERE saga_id=:saga"), {"saga": saga}).scalar_one()


def test_checkout_api_happy_path_and_duplicate(lab):
    settings, engines, sku, _ = lab
    body = request(sku).model_dump()
    with TestClient(create_app(settings, engines)) as client:
        accepted = client.post("/api/v1/checkouts", json=body)
        assert accepted.status_code == 202, accepted.text
        saga = accepted.json()["saga_id"]
        order = accepted.json()["order_id"]
        from uuid import UUID
        # API has persisted a job but execution belongs to the separate worker.
        Coordinator(engines).run_new(UUID(saga))
        detail = client.get(f"/api/v1/sagas/{saga}").json()
        assert detail["state"] == "COMPLETED", detail
        assert detail["amount_minor"] == 12345
        assert detail["verification"]["result"] == "PASS"
        assert len(detail["steps"]) == 5
        assert all(s["state"] == "SUCCEEDED" for s in detail["steps"])
        timeline = client.get(f"/api/v1/sagas/{saga}/timeline").json()
        assert len(timeline["attempts"]) == 5
        assert all(a["outcome"] == "SUCCEEDED" for a in timeline["attempts"])
        assert any(e["operation"] == "VERIFY_CHECKOUT" and e["outcome"] == "PASS" for e in timeline["events"])
        repeat = client.post("/api/v1/checkouts", json=body)
        assert repeat.status_code == 202
        assert repeat.json()["saga_id"] == saga and repeat.json()["order_id"] == order
        assert repeat.json()["duplicate"] is True
        conflict = client.post("/api/v1/checkouts", json={**body, "quantity": 2})
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"
    from uuid import UUID
    saga = UUID(saga)
    for name, table, receipts in (("order", "orders", 2), ("inventory", "reservations", 2), ("payment", "payments", 1)):
        assert count(engines[name], table, saga) == 1
        assert count(engines[name], "command_receipts", saga) == receipts
        assert count(engines[name], "outbox", saga) == receipts
    with engines["payment"].connect() as conn:
        ledger = conn.execute(text("SELECT l.type,l.amount_minor FROM ledger l JOIN payments p ON p.payment_id=l.payment_id WHERE p.saga_id=:saga"), {"saga": saga}).all()
        assert ledger == [("CAPTURE", 12345)]
    with engines["inventory"].connect() as conn:
        stock = conn.execute(text("SELECT available,reserved,sold FROM stock WHERE sku=:sku"), {"sku": sku}).one()
        assert tuple(stock) == (0, 0, 1)
    # Direct service replay is safe as well, not merely duplicate HTTP filtering.
    with engines["control"].connect() as conn:
        frozen = conn.execute(text("SELECT request_json FROM sagas WHERE saga_id=:saga"), {"saga": saga}).scalar_one()
    coordinator = Coordinator(engines)
    for service, command in workflow_commands(saga, frozen):
        assert coordinator.services[service].execute(command)["status"] == "ALREADY_APPLIED"
    assert count(engines["payment"], "outbox", saga) == 1


def test_concurrent_duplicate_submission(lab):
    _, engines, sku, _ = lab
    coordinator = Coordinator(engines)
    data = request(sku)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: coordinator.submit(data), range(2)))
    assert len({r["saga_id"] for r, _ in results}) == 1
    assert sum(is_new for _, is_new in results) == 1
    saga = results[0][0]["saga_id"]
    # Even two concurrent start requests cannot both win the state claim.
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(coordinator.run_new, [saga, saga]))
    assert coordinator.detail(saga)["state"] == "COMPLETED"
    assert count(engines["payment"], "payments", saga) == 1
    assert count(engines["payment"], "command_receipts", saga) == 1


def test_two_orders_compete_for_last_unit(lab):
    _, engines, sku, _ = lab
    coordinator = Coordinator(engines)
    ids = [coordinator.submit(request(sku))[0]["saga_id"] for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(coordinator.run_new, ids))
    results = [coordinator.detail(saga) for saga in ids]
    assert sorted(r["state"] for r in results) == ["COMPLETED", "MANUAL_REQUIRED"]
    loser = next(r for r in results if r["state"] == "MANUAL_REQUIRED")
    assert loser["current_step"] == "RESERVE_STOCK"
    reserve = next(s for s in loser["steps"] if s["step_name"] == "RESERVE_STOCK")
    assert reserve["last_error"] == "INSUFFICIENT_STOCK"
    assert count(engines["payment"], "payments", loser["saga_id"]) == 0
    with engines["inventory"].connect() as conn:
        stock = conn.execute(text("SELECT available,reserved,sold FROM stock WHERE sku=:sku"), {"sku": sku}).one()
        assert tuple(stock) == (0, 0, 1)


def test_action_receipt_outbox_atomic_rollback(lab):
    _, engines, sku, extra = lab
    saga = uuid4()
    extra.append(saga)

    class AbortAfterEffect(InventoryService):
        def apply(self, conn, command):
            super().apply(conn, command)
            raise DomainRejected("TEST_ROLLBACK")

    command = Command(saga, "RESERVE_STOCK", {"sku": sku, "quantity": 1})
    with pytest.raises(DomainRejected, match="TEST_ROLLBACK"):
        AbortAfterEffect(engines["inventory"]).execute(command)
    assert count(engines["inventory"], "reservations", saga) == 0
    assert count(engines["inventory"], "command_receipts", saga) == 0
    assert count(engines["inventory"], "outbox", saga) == 0
    with engines["inventory"].connect() as conn:
        assert tuple(conn.execute(text("SELECT available,reserved,sold FROM stock WHERE sku=:sku"),
                                  {"sku": sku}).one()) == (1, 0, 0)
