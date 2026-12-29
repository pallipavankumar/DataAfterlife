"""Four independent PostgreSQL stores: actual compensation and recovery."""
import os
import sys
import subprocess
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID
import pytest
from sqlalchemy import text
from fastapi.testclient import TestClient
from app.coordinator import Coordinator
from app.worker import Worker
from app.faults import arm_fault
from app.plan_store import simulate
from app.recovery import approve,get_execution
from app.services.commands import DomainRejected
from app.main import create_app
from test_checkout_postgres import lab,request,count
from test_worker_postgres import incident,make_due
from test_planner_postgres import interrupted

pytestmark=[pytest.mark.integration,pytest.mark.skipif(os.getenv("DA_INTEGRATION")!="1",reason="Requires four running PostgreSQL stores.")]


def failed(engines,sku,scenario="F6"):
    key=sku+"-"+scenario
    arm_fault(engines["control"],key,scenario,1,120)
    coordinator=Coordinator(engines)
    saga=coordinator.submit(request(sku,key))[0]["saga_id"]
    assert Worker(coordinator).process_one(saga)
    assert coordinator.detail(saga)["state"]=="MANUAL_REQUIRED"
    return coordinator,saga,incident(engines,saga)["incident_id"]


def choose(engines,iid,name):
    batch=simulate(engines,iid)
    assert batch["fresh"]
    plan=next(c for c in batch["candidates"] if c["plan_type"]==name)
    assert plan["status"] in ("SELECTED","ELIGIBLE"),plan
    return batch,plan


def assert_compensated(engines,coordinator,saga,run):
    detail=coordinator.detail(saga)
    assert detail["state"]=="COMPENSATED",detail
    assert detail["verification"]["result"]=="PASS",detail
    assert incident(engines,saga)["status"]=="RESOLVED"
    result=get_execution(engines,run)
    assert result["state"]=="VERIFIED",result
    assert result["verification"]["net_payment_minor"]==0
    assert count(engines["payment"],"payments",saga)==1
    assert count(engines["payment"],"command_receipts",saga)==2
    with engines["payment"].connect() as conn:
        rows=conn.execute(text("SELECT l.type,l.amount_minor FROM ledger l JOIN payments p USING(payment_id) WHERE p.saga_id=:s"),
                          {"s":saga}).all()
        assert dict(rows)=={"CAPTURE":12345,"REFUND":12345}
    with engines["inventory"].connect() as conn:
        assert conn.execute(text("SELECT state FROM reservations WHERE saga_id=:s"),{"s":saga}).scalar_one() in ("RELEASED","RESTOCKED")
    return result


def test_f6_compensation_and_idempotent_approval(lab):
    settings,engines,sku,_=lab
    coordinator,saga,iid=failed(engines,sku)
    batch,plan=choose(engines,iid,"COMPENSATE")
    assert plan["status"]=="SELECTED"
    url=f"/api/v1/incidents/{iid}/execute"
    body={"plan_id":str(plan["plan_id"]),"expected_snapshot_version":batch["snapshot_hash"]}
    with TestClient(create_app(settings,engines)) as client:
        headers={"X-Admin-Token":settings.admin_token}
        denied=client.post(url,json=body)
        assert denied.status_code==403
        response=client.post(url,json=body,headers=headers)
        assert response.status_code==202,response.text
        queued=response.json()
        assert queued["state"]=="QUEUED"
        assert client.post(url,json=body,headers=headers).json()["run_id"]==queued["run_id"]
        assert coordinator.detail(saga)["state"]=="RECOVERING"
        assert Worker(coordinator).process_one(saga)
        result=assert_compensated(engines,coordinator,saga,UUID(queued["run_id"]))
        assert all(a["state"]=="SUCCEEDED" for a in result["actions"])
        assert client.get(f"/api/v1/recovery-runs/{queued['run_id']}",headers=headers).json()["state"]=="VERIFIED"
        assert client.post(url,json=body,headers=headers).json()["run_id"]==queued["run_id"]


def test_f8_real_worker_restart_mid_refund(lab):
    _,engines,sku,_=lab
    coordinator,saga,iid=failed(engines,sku,"F8")
    batch,plan=choose(engines,iid,"COMPENSATE")
    run=approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])["run_id"]
    args=[sys.executable,"-m","app.worker","--once","--saga-id",str(saga),"--lease-seconds","5"]
    first=subprocess.run(args,cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=35)
    assert first.returncode==75,(first.stdout,first.stderr)
    crashed=get_execution(engines,run)
    refund=next(a for a in crashed["actions"] if a["action_type"]=="REFUND_PAYMENT")
    assert refund["state"]=="DISPATCHED"
    assert count(engines["payment"],"command_receipts",saga)==2
    assert coordinator.detail(saga)["state"]=="RECOVERING"
    time.sleep(5.2)
    second=subprocess.run(args,cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=35)
    assert second.returncode==0,(second.stdout,second.stderr)
    result=assert_compensated(engines,coordinator,saga,run)
    assert next(a for a in result["actions"] if a["action_type"]=="REFUND_PAYMENT")["attempts"]==1


def test_resume_approved_f2_without_recapture(lab):
    _,engines,sku,_=lab
    coordinator,saga,iid=interrupted(engines,sku,"F2")
    batch,plan=choose(engines,iid,"RESUME_FORWARD")
    run=approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])["run_id"]
    assert Worker(coordinator).process_one(saga)
    result=get_execution(engines,run)
    assert result["state"]=="VERIFIED",result
    assert coordinator.detail(saga)["state"]=="COMPLETED"
    assert count(engines["payment"],"command_receipts",saga)==1


@pytest.mark.parametrize("after_approval",[False,True])
def test_stale_stock_rejects_execution(lab,after_approval):
    _,engines,sku,_=lab
    coordinator,saga,iid=failed(engines,sku)
    batch,plan=choose(engines,iid,"COMPENSATE")
    if after_approval:
        run=approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])["run_id"]
    with engines["inventory"].begin() as conn:
        conn.execute(text("UPDATE stock SET version=version+1 WHERE sku=:sku"),{"sku":sku})
    if after_approval:
        assert Worker(coordinator).process_one(saga)
        assert get_execution(engines,run)["state"]=="STALE"
    else:
        with pytest.raises(DomainRejected,match="STALE_PLAN"):
            approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])
    assert count(engines["payment"],"command_receipts",saga)==1
    assert coordinator.detail(saga)["state"]!="COMPENSATED"


def test_concurrent_competing_plans(lab):
    _,engines,sku,_=lab
    coordinator,saga,iid=interrupted(engines,sku,"F2")
    batch,forward=choose(engines,iid,"RESUME_FORWARD")
    comp=next(c for c in batch["candidates"] if c["plan_type"]=="COMPENSATE")
    def queue(plan):
        try:
            return approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])["run_id"]
        except DomainRejected as e:
            assert e.code in ("RECOVERY_CONFLICT","STALE_PLAN")
            return None
    with ThreadPoolExecutor(2) as pool:
        runs=list(pool.map(queue,[forward,comp]))
    assert sum(r is not None for r in runs)==1
    assert Worker(coordinator).process_one(saga)
    assert coordinator.detail(saga)["state"] in ("COMPLETED","COMPENSATED")


def test_wait_approval_never_marks_success(lab):
    _,engines,sku,_=lab
    coordinator,saga,iid=interrupted(engines,sku,"F1")
    batch,plan=choose(engines,iid,"WAIT_AND_RECHECK")
    run=approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])["run_id"]
    assert Worker(coordinator).process_one(saga)
    assert get_execution(engines,run)["state"]=="DEFERRED"
    assert coordinator.detail(saga)["state"]=="WAITING"
    assert incident(engines,saga)["status"]=="WAITING"
    make_due(engines,saga)
    assert Worker(coordinator).process_one(saga)
    assert coordinator.detail(saga)["state"]=="COMPLETED"

@pytest.mark.parametrize("chosen",["COMPENSATE","RECONCILE_ONLY"])
def test_lost_stock_commit_restock_or_reconcile(lab,monkeypatch,chosen):
    import app.worker as wk
    from app.faults import InjectedFault
    _,engines,sku,_=lab
    coordinator=Coordinator(engines)
    saga=coordinator.submit(request(sku))[0]["saga_id"]
    original=wk.invoke
    def lose_commit(service,command,fence,fault):
        result=original(service,command,fence,fault)
        if command.action=="COMMIT_STOCK":
            raise InjectedFault("ACK_LOST_AFTER_COMMIT")
        return result
    monkeypatch.setattr(wk,"invoke",lose_commit)
    assert Worker(coordinator).process_one(saga)
    assert coordinator.detail(saga)["state"]=="WAITING"
    iid=incident(engines,saga)["incident_id"]
    batch,plan=choose(engines,iid,chosen)
    run=approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])["run_id"]
    assert Worker(coordinator).process_one(saga)
    if chosen=="COMPENSATE":
        result=assert_compensated(engines,coordinator,saga,run)
        assert any(a["action_type"]=="RESTOCK_STOCK" for a in result["actions"])
        with engines["inventory"].connect() as conn:
            assert tuple(conn.execute(text("SELECT available,reserved,sold FROM stock WHERE sku=:sku"),{"sku":sku}).one())==(1,0,0)
    else:
        result=get_execution(engines,run)
        assert result["state"]=="VERIFIED",result
        assert coordinator.detail(saga)["state"]=="COMPLETED"
        assert count(engines["payment"],"command_receipts",saga)==1


def test_transient_release_failure_resumes_without_refunding_twice(lab,monkeypatch):
    import app.execution as ex
    from app.faults import InjectedFault
    _,engines,sku,_=lab
    coordinator,saga,iid=failed(engines,sku)
    batch,plan=choose(engines,iid,"COMPENSATE")
    run=approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])["run_id"]
    original=ex.invoke
    hit=False
    def fail_once(service,command,fence,fault):
        nonlocal hit
        if command.action=="RELEASE_STOCK" and not hit:
            hit=True
            raise InjectedFault("SERVICE_UNAVAILABLE")
        return original(service,command,fence,fault)
    monkeypatch.setattr(ex,"invoke",fail_once)
    assert Worker(coordinator).process_one(saga)
    assert coordinator.detail(saga)["state"]=="WAITING"
    assert get_execution(engines,run)["state"]=="WAITING"
    assert count(engines["payment"],"command_receipts",saga)==2
    make_due(engines,saga)
    assert Worker(coordinator).process_one(saga)
    result=assert_compensated(engines,coordinator,saga,run)
    assert next(a for a in result["actions"] if a["action_type"]=="REFUND_PAYMENT")["attempts"]==1
    assert next(a for a in result["actions"] if a["action_type"]=="RELEASE_STOCK")["attempts"]==2


def test_semantic_anomaly_never_closes(lab,monkeypatch):
    import app.execution as ex
    _,engines,sku,_=lab
    coordinator,saga,iid=failed(engines,sku)
    batch,plan=choose(engines,iid,"COMPENSATE")
    run=approve(engines,iid,plan["plan_id"],batch["snapshot_hash"])["run_id"]
    original=ex.invoke
    def corrupt_after_cancel(service,command,fence,fault):
        result=original(service,command,fence,fault)
        if command.action=="CANCEL_ORDER":
            with engines["order"].begin() as conn:
                conn.execute(text("UPDATE orders SET amount_minor=amount_minor+1 WHERE saga_id=:s"),{"s":saga})
        return result
    monkeypatch.setattr(ex,"invoke",corrupt_after_cancel)
    assert Worker(coordinator).process_one(saga)
    result=get_execution(engines,run)
    assert result["state"]=="MANUAL_REQUIRED",result
    assert coordinator.detail(saga)["state"]=="MANUAL_REQUIRED"
    assert incident(engines,saga)["status"]!="RESOLVED"
