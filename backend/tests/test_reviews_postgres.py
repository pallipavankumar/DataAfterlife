"""The seeded fixture creates a unique test SKU and cleans up its saga."""
from dataclasses import replace
import os

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from app.main import create_app
from app.worker import Worker
from test_checkout_postgres import lab
from test_execution_postgres import failed, choose

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(os.getenv("DA_INTEGRATION") != "1", reason="Four migrated stores required")]


@pytest.mark.parametrize("price,reject", [(1500000,False),(12345,True),(12345,False)])
def test_request_to_worker(lab, price, reject):
    settings, engines, sku, _ = lab
    settings = replace(settings, admin_token="first", role_tokens={"reviewer":"second","operator":"op","auditor":"audit"})
    with engines["order"].begin() as conn:
        conn.execute(text("UPDATE products SET price_minor=:n WHERE sku=:sku"), dict(n=price,sku=sku))
    coord, saga, iid = failed(engines, sku)
    batch, plan = choose(engines, iid, "COMPENSATE")
    url = f"/api/v1/incidents/{iid}"
    body = {"plan_id":str(plan["plan_id"]), "expected_snapshot_version":batch["snapshot_hash"]}
    def auth(key):
        return {"X-Admin-Token": key}
    with TestClient(create_app(settings,engines)) as api:
        if price >= 1500000:
            assert api.post(url+"/execute",json=body,headers=auth("first")).status_code == 409
        result = api.post(url+"/requests",json={**body,"reason":"Refund captured payment"},headers=auth("op"))
        assert result.status_code == 201, result.text
        rid = result.json()["request_id"]
        assert api.post(url+"/execute",json=body,headers=auth("first")).status_code == 409
        def decide(actor, decision="approve"):
            return api.post(f"/api/v1/approvals/{rid}/decision",headers=auth(actor),
                            json={"decision":decision,"reason":"Checked order and ledger"})
        first = decide("first", "reject" if reject else "approve")
        assert first.status_code == 200, first.text
        if reject:
            assert first.json()["status"] == "REJECTED"
            assert decide("second").status_code == 409
            assert api.post(url+"/execute",json=body,headers=auth("first")).status_code == 409
            assert coord.detail(saga)["state"] == "MANUAL_REQUIRED"
            return
        if price >= 1500000:
            assert first.json()["status"] == "PENDING"
            assert decide("first").status_code == 409
            assert coord.detail(saga)["state"] == "MANUAL_REQUIRED"
            assert decide("second").json()["status"] == "QUEUED"
        assert coord.detail(saga)["state"] == "RECOVERING"
        assert Worker(coord).process_one(saga)
        assert coord.detail(saga)["state"] == "COMPENSATED"
        assert api.get("/api/v1/approvals",headers=auth("audit")).status_code == 200
        report = api.get(url+"/report",headers=auth("audit")).json()
        assert report["runs"][0]["state"] == "VERIFIED"
        assert report["runs"][0]["verification"]["net_payment_minor"] == 0
        assert len(report["reviews"][0]["decisions"]) == (2 if price>=1500000 else 1)
        assert {"REVIEW_RECOVERY","REQUEST_RECOVERY","FINISH_RECOVERY"} <= {e["action"] for e in report["audit"]}

