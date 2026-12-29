"""Real independent store tests for durable queue, controlled faults and restart."""
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import UUID
from fastapi.testclient import TestClient
from sqlalchemy import text
import pytest
from app.coordinator import Coordinator, workflow_commands
from app.faults import arm_fault
from app.services.commands import DomainRejected
from app.worker import Worker, LeaseLost
from app.main import create_app
from test_checkout_postgres import lab, request, count

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("DA_INTEGRATION") != "1", reason="Requires four running PostgreSQL stores."),
]


def job(engines, saga):
    with engines["control"].connect() as conn:
        return dict(conn.execute(text("SELECT * FROM jobs WHERE saga_id=:saga"),
                                 {"saga": saga}).mappings().one())


def incident(engines, saga):
    with engines["control"].connect() as conn:
        return dict(conn.execute(text("SELECT * FROM incidents WHERE saga_id=:saga"),
                                 {"saga": saga}).mappings().one())


def make_due(engines, saga):
    # Advance test-only scheduled jobs, avoiding real sleeps for backoff tests.
    with engines["control"].begin() as conn:
        conn.execute(text("UPDATE jobs SET due_at=clock_timestamp() WHERE saga_id=:saga AND status='PENDING'"),
                     {"saga": saga})


@pytest.mark.parametrize("scenario,step,attempts", [
    ("F1", "CONFIRM_ORDER", 2), ("F2", "CAPTURE_PAYMENT", 1),
    ("F3", "CAPTURE_PAYMENT", 2), ("F4", "CONFIRM_ORDER", 2),
    ("F5", "RESERVE_STOCK", 2),
])
def test_recover_one_shot_fault(lab, scenario, step, attempts):
    _, engines, sku, _ = lab
    key = sku + "-" + scenario
    arm_fault(engines["control"], key, scenario, 1, 120)
    coordinator = Coordinator(engines)
    saga = coordinator.submit(request(sku, key))[0]["saga_id"]
    first = Worker(coordinator)
    assert first.process_one(saga)
    detail = coordinator.detail(saga)
    assert detail["state"] == "WAITING", detail
    assert incident(engines, saga)["status"] == "WAITING"
    assert job(engines, saga)["status"] == "PENDING"
    assert next(s for s in detail["steps"] if s["step_name"] == step)["state"] == "UNKNOWN"
    if scenario == "F2":
        assert count(engines["payment"], "payments", saga) == 1
    make_due(engines, saga)
    assert Worker(coordinator).process_one(saga)
    detail = coordinator.detail(saga)
    assert detail["state"] == "COMPLETED", detail
    assert job(engines, saga)["status"] == "DONE"
    assert incident(engines, saga)["status"] == "RESOLVED"
    assert detail["verification"]["result"] == "PASS"
    assert next(s for s in detail["steps"] if s["step_name"] == step)["attempt_count"] == attempts
    assert count(engines["payment"], "payments", saga) == 1
    assert count(engines["payment"], "command_receipts", saga) == 1
    timeline = coordinator.timeline(saga)
    event_name = "RECONCILED_APPLIED" if scenario == "F2" else "RECONCILED_NOT_APPLIED"
    assert any(event["operation"] == event_name for event in timeline["events"])


def test_retry_limit_never_captures(lab):
    _, engines, sku, _ = lab
    key = sku + "-limit"
    arm_fault(engines["control"], key, "F5", 3, 120)
    coordinator = Coordinator(engines)
    saga = coordinator.submit(request(sku, key))[0]["saga_id"]
    for _ in range(3):
        assert Worker(coordinator).process_one(saga)
        assert coordinator.detail(saga)["state"] == "WAITING"
        make_due(engines, saga)
    assert Worker(coordinator).process_one(saga)
    detail = coordinator.detail(saga)
    assert detail["state"] == "MANUAL_REQUIRED", detail
    assert incident(engines, saga)["error_type"] == "RETRY_LIMIT_EXHAUSTED"
    assert count(engines["payment"], "payments", saga) == 0
    assert next(s for s in detail["steps"] if s["step_name"] == "RESERVE_STOCK")["attempt_count"] == 3


def test_new_worker_fences_old_owner(lab):
    _, engines, sku, _ = lab
    coordinator = Coordinator(engines)
    saga = coordinator.submit(request(sku))[0]["saga_id"]
    old = Worker(coordinator)
    old_lease = old.claim(saga)
    assert old_lease is not None
    assert Worker(coordinator).claim(saga) is None
    for service in coordinator.services.values():
        service.advance_fence(saga, old_lease.token)
    # Scoped test-only lease expiry, no fake claim/result.
    with engines["control"].begin() as conn:
        conn.execute(text("UPDATE jobs SET lease_until=clock_timestamp()-interval '1 second' WHERE saga_id=:saga"),
                     {"saga": saga})
    new = Worker(coordinator)
    new_lease = new.claim(saga)
    assert new_lease is not None and new_lease.token == old_lease.token + 1
    with pytest.raises(LeaseLost):
        with old.guard(old_lease):
            pytest.fail("Old lease was accepted")
    with engines["control"].connect() as conn:
        frozen = conn.execute(text("SELECT request_json FROM sagas WHERE saga_id=:saga"),
                              {"saga": saga}).scalar_one()
    name, command = workflow_commands(saga, frozen)[0]
    coordinator.services[name].advance_fence(saga, new_lease.token)
    with pytest.raises(DomainRejected, match="STALE_FENCE"):
        coordinator.services[name].execute(command, old_lease.token)
    new._process(new_lease)
    assert coordinator.detail(saga)["state"] == "COMPLETED"


def test_process_exit_and_restart_after_capture(lab):
    _, engines, sku, _ = lab
    key = sku + "-crash"
    arm_fault(engines["control"], key, "F7", 1, 120)
    coordinator = Coordinator(engines)
    saga = coordinator.submit(request(sku, key))[0]["saga_id"]
    args = [sys.executable, "-m", "app.worker", "--once", "--saga-id", str(saga), "--lease-seconds", "5"]
    first = subprocess.run(args, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=30)
    assert first.returncode == 75, (first.stdout, first.stderr)
    assert count(engines["payment"], "payments", saga) == 1
    detail = coordinator.detail(saga)
    assert detail["state"] == "RUNNING"
    assert next(s for s in detail["steps"] if s["step_name"] == "CAPTURE_PAYMENT")["state"] == "DISPATCHED"
    # Real clock expiry; the first worker process has exited. Start a new process.
    time.sleep(5.2)
    second = subprocess.run(args, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=30)
    assert second.returncode == 0, (second.stdout, second.stderr)
    detail = coordinator.detail(saga)
    assert detail["state"] == "COMPLETED", detail
    assert detail["verification"]["result"] == "PASS"
    assert next(s for s in detail["steps"] if s["step_name"] == "CAPTURE_PAYMENT")["attempt_count"] == 1
    assert count(engines["payment"], "payments", saga) == 1
    assert incident(engines, saga)["status"] == "RESOLVED"
    assert job(engines, saga)["status"] == "DONE"


def test_api_persists_job_without_executing(lab):
    settings, engines, sku, _ = lab
    data = request(sku)
    with TestClient(create_app(settings, engines)) as client:
        resp = client.post("/api/v1/checkouts", json=data.model_dump())
        assert resp.status_code == 202
        saga = UUID(resp.json()["saga_id"])
        assert resp.json()["state"] == "RECEIVED"
        assert job(engines, saga)["status"] == "PENDING"
        assert count(engines["payment"], "payments", saga) == 0
        assert Worker(Coordinator(engines)).process_one(saga)
        assert client.get(f"/api/v1/sagas/{saga}").json()["state"] == "COMPLETED"
