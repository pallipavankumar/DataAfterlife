"""Real PostgreSQL advisory-only recovery planning integration."""
import os
from uuid import UUID
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.coordinator import Coordinator
from app.worker import Worker
from app.faults import arm_fault
from app.snapshot import capture_snapshot
from app.plan_store import simulate, get_simulation
from app.main import create_app
from test_checkout_postgres import lab, request, count
from test_worker_postgres import incident, make_due

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(os.getenv("DA_INTEGRATION") != "1", reason="Requires four running PostgreSQL stores.")]


def interrupted(engines, sku, scenario):
    key = sku + "-plan"
    arm_fault(engines["control"], key, scenario, 1, 120)
    coordinator = Coordinator(engines)
    saga = coordinator.submit(request(sku, key))[0]["saga_id"]
    assert Worker(coordinator).process_one(saga)
    assert coordinator.detail(saga)["state"] == "WAITING"
    return coordinator, saga, incident(engines, saga)["incident_id"]


def selected(batch):
    return next(c for c in batch["candidates"] if c["plan_id"] == batch["recommended_plan_id"])


def test_simulation_api_is_read_only_and_old_batches_are_stale(lab):
    settings, engines, sku, _ = lab
    coordinator, saga, iid = interrupted(engines, sku, "F2")
    before = capture_snapshot(engines, iid)
    with TestClient(create_app(settings, engines)) as client:
        url = f"/api/v1/incidents/{iid}"
        assert client.post(url + "/simulate").status_code == 403
        headers = {"X-Admin-Token": settings.admin_token}
        response = client.post(url + "/simulate", headers=headers)
        assert response.status_code == 201, response.text
        batch = response.json()
        assert batch["fresh"] and batch["advisory_only"]
        assert selected(batch)["plan_type"] == "RESUME_FORWARD"
        compensation = next(c for c in batch["candidates"] if c["plan_type"] == "COMPENSATE")
        assert compensation["status"] == "ELIGIBLE"
        assert compensation["simulation_result"]["net_payment_minor"] == 0
        assert before["snapshot_hash"] == capture_snapshot(engines, iid)["snapshot_hash"]
        assert count(engines["payment"], "payments", saga) == 1
        assert count(engines["payment"], "command_receipts", saga) == 1
        second = client.post(url + "/simulate", headers=headers).json()
        old = client.get(url + "/plans", headers=headers, params={"simulation_id": batch["simulation_id"]}).json()
        assert not old["fresh"] and selected(old)["status"] == "STALE"
        assert second["fresh"]
        make_due(engines, saga)
        assert Worker(coordinator).process_one(saga)
        assert coordinator.detail(saga)["state"] == "COMPLETED"
        latest = client.get(url + "/plans", headers=headers).json()
        assert not latest["fresh"] and selected(latest)["status"] == "STALE"
        assert client.post(url + "/simulate", headers=headers).status_code == 409
        assert count(engines["payment"], "payments", saga) == 1


def test_unknown_absent_receipt_recommends_wait(lab):
    _, engines, sku, _ = lab
    _, saga, iid = interrupted(engines, sku, "F1")
    batch = simulate(engines, iid)
    assert batch["fresh"]
    assert selected(batch)["plan_type"] == "WAIT_AND_RECHECK"
    assert count(engines["payment"], "payments", saga) == 1
    assert all(c["status"] == "REJECTED" for c in batch["candidates"]
               if c["plan_type"] in ("RESUME_FORWARD", "COMPENSATE"))


def test_changed_stock_version_stales_plan(lab):
    _, engines, sku, _ = lab
    _, _, iid = interrupted(engines, sku, "F2")
    batch = simulate(engines, iid)
    assert batch["fresh"]
    with engines["inventory"].begin() as conn:
        conn.execute(text("UPDATE stock SET version=version+1 WHERE sku=:sku"), {"sku": sku})
    old = get_simulation(engines, iid, batch["simulation_id"])
    assert not old["fresh"] and selected(old)["status"] == "STALE"

def test_read_only_workbench_during_lost_ack(lab):
    settings, engines, sku, _ = lab
    _, saga, iid = interrupted(engines, sku, "F2")
    before = capture_snapshot(engines, iid)
    with TestClient(create_app(settings, engines)) as client:
        response = client.get(f"/api/v1/sagas/{saga}/replay")
        assert response.status_code == 200, response.text
        frames = response.json()["frames"]
        assert frames[-1]["payment_state"] == "CAPTURED"
        scan = client.get("/api/v1/watch")
        assert scan.status_code == 200, scan.text
        alert = next(a for a in scan.json()["items"] if a["saga_id"] == str(saga))
        assert alert["exposure_minor"] == frames[-1]["captured_minor"]
        assert alert["held"] == frames[-1]["held"]
        url = f"/api/v1/incidents/{iid}/sandbox"
        assert client.get(url).json()["selected"] == "RESUME_FORWARD"
        assert client.get(url+"?scenario=payment_offline").json()["selected"] == "WAIT_AND_RECHECK"
        assert before["snapshot_hash"] == capture_snapshot(engines, iid)["snapshot_hash"]
        assert count(engines["payment"], "payments", saga) == 1

