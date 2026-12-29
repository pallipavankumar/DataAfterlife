from dataclasses import replace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.config import load_settings, STORES
from app.main import create_app
from app.reviews import required_votes, next_status, review_gate
from app.services.commands import DomainRejected

BASE = "/api/v1"
IID = uuid4()
RID = uuid4()
PLAN = {"plan_id": str(uuid4()), "expected_snapshot_version": "a"*64}
VOTE = {"decision": "approve", "reason": "Checked payment evidence"}


def config():
    return load_settings({"DEMO_MODE": "true", "DEMO_ADMIN_TOKEN": "adm",
                          "DEMO_OPERATOR_TOKEN": "ops", "DEMO_AUDITOR_TOKEN": "read",
                          "DEMO_REVIEWER_TOKEN": "second",
                          **{name.upper()+"_DB_PASSWORD": "test-"+name for name in STORES}})


def headers(token):
    return {"X-Admin-Token": token, "X-Role": "admin"}


def client(settings=None):
    return TestClient(create_app(settings or config(), {n: MagicMock() for n in STORES}))


def test_identity_from_unique_server_secret_only():
    with client() as api:
        for key, name, role in [("adm","admin","admin"),("second","reviewer","admin"),
                                ("ops","operator","operator"),("read","auditor","auditor")]:
            result = api.get(BASE+"/admin/session", headers=headers(key)).json()
            assert result["actor"] == "demo-"+name and result["role"] == role
        assert api.get(BASE+"/admin/session", headers=headers("unknown")).status_code == 403
    with client(replace(config(), role_tokens={"auditor": "adm"})) as api:
        assert api.get(BASE+"/admin/session", headers=headers("adm")).status_code == 403
    with client(replace(config(), demo_mode=False)) as api:
        assert api.get(BASE+"/admin/session", headers=headers("adm")).status_code == 403


def test_access_matrix_and_forged_fields():
    path = BASE+f"/incidents/{IID}"
    decision = BASE+f"/approvals/{RID}/decision"
    with client() as api:
        for token in ["ops", "read", "invalid"]:
            h = headers(token)
            assert api.post(path+"/execute", json=PLAN, headers=h).status_code == 403
            assert api.post(decision, json=VOTE, headers=h).status_code == 403
            assert api.post(BASE+"/admin/predictions/refresh", headers=h).status_code == 403
            assert api.get(BASE+"/admin/schema-sources", headers=h).status_code == 403
        for token in ["adm", "second", "read"]:
            assert api.post(path+"/requests", json={**PLAN, "reason":"Refund"}, headers=headers(token)).status_code == 403
        assert api.post(path+"/simulate", headers=headers("read")).status_code == 403
        assert api.get(BASE+"/admin/audit", headers=headers("ops")).status_code == 403
        assert api.get(BASE+"/approvals").status_code == 403
        assert api.get(path+"/report").status_code == 403
        for change in [{"reason":"   "},{"actor":"demo-reviewer"},{"decision":"skip"}]:
            assert api.post(decision, json={**VOTE, **change}, headers=headers("adm")).status_code == 422
        assert api.post(path+"/requests", json={**PLAN,"reason":"Refund","amount_minor":1},
                        headers=headers("ops")).status_code == 422


def test_role_bound_endpoints(monkeypatch):
    requester = MagicMock(return_value={"request_id": str(RID)})
    reviewer = MagicMock(return_value={"status":"PENDING"})
    monkeypatch.setattr("app.main.approve", requester)
    monkeypatch.setattr("app.main.decide", reviewer)
    monkeypatch.setattr("app.main.incident_report", lambda engine, iid: {"incident": str(iid)})
    with client() as api:
        path = BASE+f"/incidents/{IID}"
        assert api.post(path+"/requests", json={**PLAN,"reason":"Refund"}, headers=headers("ops")).status_code == 201
        assert requester.call_args.kwargs == dict(actor="demo-operator", mode="request", reason="Refund")
        assert api.post(BASE+f"/approvals/{RID}/decision", json=VOTE, headers=headers("second")).status_code == 200
        assert reviewer.call_args.args[1:] == (RID, "demo-reviewer", "approve", VOTE["reason"])
        result = api.get(path+"/report", headers=headers("read"))
        assert result.json() == {"incident":str(IID)}
        assert result.headers["cache-control"] == "no-store"


def test_threshold_and_direct_execution_guard():
    assert [required_votes(a) for a in [0,1499999,1500000,5500000]] == [1,1,2,2]
    for invalid in [None,True,-1,"1"]:
        with pytest.raises(DomainRejected):
            required_votes(invalid)
    plan = dict(incident_id=IID, plan_id=uuid4(), policy_version="v1")
    db = MagicMock()
    db.execute.return_value.first.return_value = None
    with pytest.raises(DomainRejected, match="REVIEW_REQUIRED"):
        review_gate(db, plan, 1500000, "admin", "direct", None, None)
    assert review_gate(db, plan, 2500, "admin", "direct", None, None) is None
    db.execute.return_value.first.return_value = (1,)
    with pytest.raises(DomainRejected, match="REVIEW_REQUIRED"):
        review_gate(db, plan, 2500, "admin", "direct", None, None)


def test_votes_and_closure():
    item = dict(status="PENDING", requested_by="op", decisions=[], required_votes=2)
    assert next_status(item,"first","approve") == "PENDING"
    assert next_status(dict(item,required_votes=1),"first","approve") == "QUEUED"
    item["decisions"].append({"actor":"first","decision":"approve"})
    for actor in ["op","first"]:
        with pytest.raises(DomainRejected, match="DISTINCT"):
            next_status(item,actor,"approve")
    assert next_status(item,"second","approve") == "QUEUED"
    assert next_status(item,"second","reject") == "REJECTED"
    for state in ["REJECTED","QUEUED","STALE"]:
        with pytest.raises(DomainRejected, match="CLOSED"):
            next_status(dict(item,status=state),"second","approve")

