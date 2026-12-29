"""Real PostgreSQL checks for persisted analysis, policy versions and risk dispatch order."""
import os
from fastapi.testclient import TestClient
from sqlalchemy import text
import pytest
from app.coordinator import Coordinator
from app.worker import Worker
from app.faults import arm_fault
from app.main import create_app
from app.risk import RiskPolicy, DEFAULT_WEIGHTS
from app.risk_store import active_policy, activate_policy
from app.services.commands import DomainRejected
from test_checkout_postgres import lab, request, count
from test_worker_postgres import make_due, incident

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("DA_INTEGRATION") != "1", reason="Requires four running PostgreSQL stores."),
]


def test_risk_dependency_snapshot_and_history(lab):
    settings, engines, sku, _ = lab
    key = sku + "-risk"
    arm_fault(engines["control"], key, "F1", 2, 120)
    coordinator = Coordinator(engines)
    saga = coordinator.submit(request(sku, key))[0]["saga_id"]
    assert Worker(coordinator).process_one(saga)
    first = incident(engines, saga)
    assert first["status"] == "WAITING"
    assert first["risk_score"] is not None and first["risk_tier"] is not None
    assert first["dependency_analysis"]["affected_steps"] == ["CONFIRM_ORDER", "COMMIT_STOCK"]
    assert first["risk_factors"]["policy_version"] == first["risk_policy_version"]
    assert sum(first["risk_factors"]["contributions"].values()) == pytest.approx(float(first["risk_score"]), abs=0.01)
    before = count(engines["payment"], "payments", saga)
    with TestClient(create_app(settings, engines)) as client:
        impact = client.get(f"/api/v1/sagas/{saga}/dependencies")
        assert impact.status_code == 200, impact.text
        assert impact.json()["affected_steps"] == ["CONFIRM_ORDER", "COMMIT_STOCK"]
        response = client.get(f"/api/v1/incidents/{first['incident_id']}")
        assert response.status_code == 200, response.text
        assert response.json()["risk_score"] == float(first["risk_score"])
        assert response.json()["affected_steps"] == ["CONFIRM_ORDER", "COMMIT_STOCK"]
        listed = client.get("/api/v1/incidents", params={"status": "WAITING", "tier": first["risk_tier"]})
        assert listed.status_code == 200
        assert all(row["risk_tier"] == first["risk_tier"] and row["status"] == "WAITING"
                   for row in listed.json()["items"])
        history = client.get(f"/api/v1/incidents/{first['incident_id']}/assessments").json()
        assert len(history["items"]) == 1
    assert count(engines["payment"], "payments", saga) == before
    make_due(engines, saga)
    assert Worker(coordinator).process_one(saga)
    make_due(engines, saga)
    assert Worker(coordinator).process_one(saga)
    assert coordinator.detail(saga)["state"] == "COMPLETED"
    assert incident(engines, saga)["status"] == "RESOLVED"
    with engines["control"].connect() as conn:
        rows = conn.execute(text(
            "SELECT risk_score FROM incident_assessments WHERE incident_id=:id ORDER BY assessed_at"
        ), {"id": first["incident_id"]}).scalars().all()
        assert len(rows) == 2 and rows[0] == first["risk_score"]


def test_versioned_policy_activation_and_stale_update_rollback(lab):
    settings, engines, _, _ = lab
    with engines["control"].connect() as conn:
        tx = conn.begin()
        try:
            previous = active_policy(conn)
            policy = RiskPolicy(amount_threshold_minor=1500000, sla_ms=12000,
                                risk_weights=DEFAULT_WEIGHTS)
            created = activate_policy(conn, previous["policy_version"], policy)
            assert created["policy_version"] != previous["policy_version"]
            assert created["settings"]["sla_ms"] == 12000
            old = conn.execute(text("SELECT settings FROM policies WHERE policy_version=:version"),
                               {"version": previous["policy_version"]}).scalar_one()
            assert old == previous["settings"]
            assert conn.execute(text(
                "SELECT count(*) FROM audit_log WHERE policy_version=:version AND action='ACTIVATE_RISK_POLICY'"
            ), {"version": created["policy_version"]}).scalar_one() == 1
            with pytest.raises(DomainRejected, match="POLICY_VERSION_CONFLICT"):
                activate_policy(conn, previous["policy_version"], policy)
        finally:
            tx.rollback()  # preserve the user's active policy and historical records
    with engines["control"].connect() as conn:
        assert active_policy(conn)["policy_version"] == previous["policy_version"]
    with TestClient(create_app(settings, engines)) as client:
        assert client.get("/api/v1/policies/active").json()["policy_version"] == previous["policy_version"]


def test_claim_prioritizes_risk_and_ages_due_jobs(lab):
    _, engines, sku, _ = lab
    with engines["inventory"].begin() as conn:
        conn.execute(text("UPDATE stock SET available=2,initial_total=2 WHERE sku=:sku"), {"sku": sku})
    coordinator = Coordinator(engines)
    ids = []
    for scenario in ("F5", "F2"):
        key = sku + "-" + scenario
        arm_fault(engines["control"], key, scenario, 1, 120)
        saga = coordinator.submit(request(sku, key))[0]["saga_id"]
        ids.append(saga)
        assert Worker(coordinator).process_one(saga)
        assert coordinator.detail(saga)["state"] == "WAITING"
    risks = {saga: incident(engines, saga) for saga in ids}
    expected = sorted(ids, key=lambda s: (-risks[s]["risk_score"], risks[s]["detected_at"]))[0]
    other = next(saga for saga in ids if saga != expected)
    for saga in ids:
        make_due(engines, saga)
    claim_worker = Worker(coordinator)
    lease = claim_worker.claim(scope=tuple(ids))
    assert lease is not None and lease.saga_id == expected
    # The test did not dispatch anything. Release just this scoped test claim,
    # then age the other due job to verify starvation protection.
    with claim_worker.guard(lease) as conn:
        claim_worker._release(conn, lease, "PENDING")
    with engines["control"].begin() as conn:
        conn.execute(text("UPDATE jobs SET due_at=clock_timestamp()-interval '31 seconds' WHERE saga_id=:saga"),
                     {"saga": other})
    aged_worker = Worker(coordinator)
    aged = aged_worker.claim(scope=tuple(ids))
    assert aged is not None and aged.saga_id == other
    aged_worker._process(aged)
    assert coordinator.detail(other)["state"] == "COMPLETED"
    assert Worker(coordinator).process_one(expected)
    assert coordinator.detail(expected)["state"] == "COMPLETED"
