"""Pure verification tests using copied, controlled facts."""
from copy import deepcopy
from uuid import UUID
import pytest
from app.live_verification import check_progress, domain_commands, facts_for, transition, terminal_result
from app.planner import compare
from app.services.commands import DomainRejected
from test_planner import fixture, candidates


def context(name="COMPENSATE"):
    snapshot=fixture()
    context=snapshot["data"]
    saga=UUID(context["control"]["saga"]["saga_id"])
    frozen=context["control"]["saga"]["request_json"]
    original=context["stores"]
    for st in original.values():
        st["unexpected_command_ids"]=[]
    actions=candidates(compare(snapshot))[name]["actions"]
    current=deepcopy(original)
    for service,command in domain_commands(saga,actions):
        current[service]["receipts"].setdefault(command.action,{"status":"NOT_FOUND"})
    return saga,frozen,original,current,actions


def apply_prefix(saga,frozen,current,actions,count):
    model=facts_for(current)
    journal={}
    for service,command in domain_commands(saga,actions)[:count]:
        result=transition(model,saga,command,frozen)
        current[service]["receipts"][command.action]={"status":"APPLIED","receipt":{"result":result}}
        journal[command.action]="DISPATCHED"
    for st in current.values():
        st["facts"]={key:deepcopy(model[key]) for key in st["facts"]}
    return journal


def test_verified_compensation_actual_prefix():
    saga,frozen,old,current,actions=context()
    journal=apply_prefix(saga,frozen,current,actions,3)
    facts,effects=check_progress(old,current,saga,actions,journal,frozen)
    assert len(effects)==3
    actual=terminal_result(facts,frozen,True,True)
    assert actual["result"]=="PASS"
    assert actual["net_payment_minor"]==0
    assert actual["target"]=="COMPENSATED"
    assert current["inventory"]["facts"]["stock"]["available"]==5


def test_partial_refund_cannot_be_terminal():
    saga,frozen,old,current,actions=context()
    journal=apply_prefix(saga,frozen,current,actions,1)
    facts,effects=check_progress(old,current,saga,actions,journal,frozen)
    assert effects=={"REFUND_PAYMENT"}
    assert terminal_result(facts,frozen,True,False)["result"]=="FAIL"


@pytest.mark.parametrize("change",["unexpected_receipt","undispatched","version","ledger","receipt_result","ack_missing"])
def test_progress_conflicts_block_execution(change):
    saga,frozen,old,current,actions=context()
    journal=apply_prefix(saga,frozen,current,actions,1)
    if change=="unexpected_receipt":
        current["order"]["unexpected_command_ids"]=["unrelated"]
    elif change=="undispatched":
        journal={}
    elif change=="version":
        current["inventory"]["facts"]["stock"]["version"]+=1
    elif change=="ledger":
        current["payment"]["facts"]["ledger"][1]["amount_minor"]=1
    elif change=="receipt_result":
        current["payment"]["receipts"]["REFUND_PAYMENT"]["receipt"]["result"]["amount_minor"]=1
    else:
        journal["REFUND_PAYMENT"]="SUCCEEDED"
        current["payment"]["receipts"]["REFUND_PAYMENT"]={"status":"NOT_FOUND"}
    with pytest.raises(DomainRejected):
        check_progress(old,current,saga,actions,journal,frozen)


def test_forward_completion_after_approved_resume():
    saga,frozen,old,current,actions=context("RESUME_FORWARD")
    journal=apply_prefix(saga,frozen,current,actions,2)
    facts,effects=check_progress(old,current,saga,actions,journal,frozen)
    result=terminal_result(facts,frozen,False,True)
    assert result["result"]=="PASS"
    assert result["net_payment_minor"]==12345
    assert effects=={"CONFIRM_ORDER","COMMIT_STOCK"}


def test_non_fenced_compensation_never_opens_connection():
    from app.services.order import OrderService
    from app.services.commands import Command
    saga,frozen,_,_,_=context()
    with pytest.raises(DomainRejected,match="FENCE_REQUIRED"):
        OrderService(None).execute(Command(saga,"CANCEL_ORDER",{"order_id":frozen["order_id"]},0))


def test_permanent_confirm_fault_never_dispatches():
    from app.faults import invoke
    with pytest.raises(DomainRejected,match="CONFIRMATION_POLICY_REJECTED"):
        invoke(None,None,1,{"scenario":"F6","mode":"PERMANENT_REJECTION"})


def test_recovery_api_schema_and_admin_gate():
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from app.config import load_settings
    from app.main import create_app
    from uuid import uuid4
    settings=replace(load_settings(),admin_token="test-token")
    # Use real engine objects but no connection is opened for an unauthorized call.
    app=create_app(settings)
    with TestClient(app) as client:
        assert client.post(f"/api/v1/incidents/{uuid4()}/execute",json={"plan_id":str(uuid4()),"expected_snapshot_version":"a"*64}).status_code==403
        assert client.get(f"/api/v1/recovery-runs/{uuid4()}").status_code==403
        assert client.post(f"/api/v1/incidents/{uuid4()}/execute",headers={"X-Admin-Token":"test-token"},
                           json={"plan_id":str(uuid4()),"expected_snapshot_version":"bad"}).status_code==422
