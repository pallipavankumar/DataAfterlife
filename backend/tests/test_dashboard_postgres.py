"""Dashboard projections against actual isolated PostgreSQL stores."""
import os
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from app.coordinator import Coordinator
from app.worker import Worker
from app.main import create_app
from test_checkout_postgres import lab, request

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.getenv("DA_INTEGRATION") != "1", reason="Requires four running PostgreSQL stores.")]


def test_actual_dashboard_and_register(lab):
    settings, engines, sku, _ = lab
    coordinator = Coordinator(engines)
    saga = coordinator.submit(request(sku, sku + "-dashboard"))[0]["saga_id"]
    assert Worker(coordinator).process_one(saga)
    with TestClient(create_app(settings, engines)) as api:
        response = api.get("/api/v1/dashboard?hours=24")
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["total_sagas"] == sum(data["states"].values())
        assert data["verified_sagas"] == data["states"].get("COMPLETED", 0) + data["states"].get("COMPENSATED", 0)
        assert data["total_sagas"] >= 1
        assert sum(t["total"] for t in data["trend"]) == data["total_sagas"]
        assert any(s["attempts"] > 0 for s in data["services"])
        register = api.get("/api/v1/sagas", params={"search": str(saga), "limit": 1})
        assert register.status_code == 200, register.text
        row = register.json()["items"][0]
        assert row["saga_id"] == str(saga)
        assert row["sku"] == sku
        assert row["amount_minor"] == coordinator.detail(saga)["amount_minor"]
        assert api.get("/api/v1/admin/audit").status_code == 403
        audit = api.get("/api/v1/admin/audit?limit=5", headers={"X-Admin-Token": settings.admin_token})
        assert audit.status_code == 200, audit.text
        assert len(audit.json()["items"]) <= 5
        assert audit.json()["total"] >= len(audit.json()["items"])
