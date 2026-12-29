"""Offline recovery candidate tests: copied facts never mutate the input."""
from copy import deepcopy
from uuid import uuid4, uuid5
import pytest
from app.coordinator import workflow_commands
from app.planner import compare, objective, _forward_effect
from app.seed import POLICY


def fixture(prefix=3, uncertain="CAPTURE_PAYMENT"):
    saga = uuid4()
    frozen = dict(order_id=str(uuid4()), customer_id="demo-c001", sku="TEST-SKU",
                  quantity=1, unit_price_minor=12345, amount_minor=12345)
    facts = dict(order=None, items=[], product={"active": True}, reservations=[],
                 stock=dict(available=5, reserved=0, sold=0, initial_total=5, version=0),
                 payment=None, ledger=[])
    commands = workflow_commands(saga, frozen)
    steps, receipts = [], {}
    for index, (_, command) in enumerate(commands):
        action = command.action
        if index < prefix:
            _forward_effect(facts, action, saga, frozen)
            if action in ("CREATE_ORDER", "CONFIRM_ORDER"):
                result = {k: v for k, v in facts["order"].items() if k != "customer_id"}
            elif action in ("RESERVE_STOCK", "COMMIT_STOCK"):
                result = dict(facts["reservations"][0])
                result["quantity"] = result.pop("qty")
            else:
                result = dict(facts["payment"], mode="MOCK")
            receipts[action] = dict(status="APPLIED", receipt={"result": result})
        else:
            receipts[action] = dict(status="NOT_FOUND")
        state = "UNKNOWN" if action == uncertain else "SUCCEEDED" if index < prefix else "PENDING"
        steps.append(dict(step_name=action, command_id=str(command.id), state=state,
                          attempt_count=int(index < prefix or action == uncertain)))
    stores = {}
    for name, keys in [("order", ("order", "items", "product")),
                       ("inventory", ("stock", "reservations")), ("payment", ("payment", "ledger"))]:
        stores[name] = {"status": "READY", "facts": {key: facts[key] for key in keys},
                        "receipts": {cmd.action: receipts[cmd.action] for service, cmd in commands if service == name}}
    return {"snapshot_stable": True, "data": {"stores": stores, "control": {
        "saga": {"saga_id": str(saga), "state": "WAITING", "deadline_expired": False, "request_json": frozen},
        "incident": {"status": "WAITING"}, "policy": {"policy_version": "v1", "settings": deepcopy(POLICY)},
        "steps": steps, "jobs": [{"status": "PENDING", "rechecks": 0}]}}}


def candidates(result):
    return {c["plan_type"]: c for c in result["candidates"]}


def codes(candidate):
    return {r["code"] for r in candidate["reasons"]}


def test_lost_ack_compares_without_duplicate_capture():
    snap = fixture()
    before = deepcopy(snap)
    result = compare(snap)
    choices = candidates(result)
    assert result["selected_plan_type"] == "RESUME_FORWARD"
    assert len(choices) == 5
    forward, comp = choices["RESUME_FORWARD"], choices["COMPENSATE"]
    assert forward["simulation"]["net_payment_minor"] == 12345
    assert forward["simulation"]["verification"] == "PROJECTED_PASS"
    assert [a["action"] for a in forward["actions"]] == [
        "RECONCILE_RECEIPT", "CONFIRM_ORDER", "COMMIT_STOCK", "VERIFY_CHECKOUT"]
    assert comp["status"] == "ELIGIBLE"
    assert comp["simulation"]["net_payment_minor"] == 0
    assert comp["simulation"]["stock"]["available"] == 5
    assert comp["simulation"]["order_state"] == "CANCELLED"
    assert comp["simulation"]["reservation_state"] == "RELEASED"
    assert comp["simulation"]["payment_state"] == "REFUNDED"
    assert comp["simulation"]["verification"] == "PROJECTED_PASS"
    assert forward["score"] < comp["score"]
    assert snap == before


@pytest.mark.parametrize("condition", ["unknown", "unstable", "unavailable", "active"])
def test_uncertainty_blocks_mutations(condition):
    snap = fixture(3, "CONFIRM_ORDER") if condition == "unknown" else fixture()
    if condition == "unstable":
        snap["snapshot_stable"] = False
    elif condition == "unavailable":
        snap["data"]["stores"]["payment"] = {"status": "UNAVAILABLE", "facts": {},
                                               "receipts": {"CAPTURE_PAYMENT": {"status": "UNKNOWN"}}}
    elif condition == "active":
        snap["data"]["control"]["jobs"][0]["status"] = "RUNNING"
    result = compare(snap)
    assert result["selected_plan_type"] == "WAIT_AND_RECHECK"
    assert all(candidates(result)[name]["status"] == "REJECTED" for name in
               ("RESUME_FORWARD", "COMPENSATE", "RECONCILE_ONLY"))


@pytest.mark.parametrize("condition", ["payment_missing", "duplicate_ledger", "receipt_mismatch", "stock_conflict"])
def test_conflicts_require_manual_review(condition):
    snap = fixture()
    payment = snap["data"]["stores"]["payment"]
    if condition == "payment_missing":
        payment["facts"]["payment"] = None
    elif condition == "duplicate_ledger":
        payment["facts"]["ledger"].append(deepcopy(payment["facts"]["ledger"][0]))
    elif condition == "receipt_mismatch":
        payment["receipts"]["CAPTURE_PAYMENT"]["receipt"]["result"]["amount_minor"] = 1
    else:
        snap["data"]["stores"]["inventory"]["facts"]["stock"]["available"] = -1
    assert compare(snap)["selected_plan_type"] == "MANUAL_REQUIRED"


def test_policy_disallows_compensation():
    snap = fixture()
    snap["data"]["control"]["policy"]["settings"]["allow_compensation"] = False
    result = compare(snap)
    assert result["selected_plan_type"] == "RESUME_FORWARD"
    assert "POLICY_PROHIBITS_COMPENSATION" in codes(candidates(result)["COMPENSATE"])


def test_exhausted_retry_compensates_known_order():
    snap = fixture(1, None)
    snap["data"]["control"]["steps"][1]["attempt_count"] = 3
    result = compare(snap)
    assert result["selected_plan_type"] == "COMPENSATE"
    assert "RETRY_LIMIT_EXHAUSTED" in codes(candidates(result)["RESUME_FORWARD"])
    assert candidates(result)["COMPENSATE"]["simulation"]["net_payment_minor"] == 0


def test_expired_deadline():
    snap = fixture()
    snap["data"]["control"]["saga"]["deadline_expired"] = True
    assert compare(snap)["selected_plan_type"] == "MANUAL_REQUIRED"


def test_full_prefix_reconciles_and_simulates_restock():
    result = compare(fixture(5, "COMMIT_STOCK"))
    assert result["selected_plan_type"] == "RECONCILE_ONLY"
    comp = candidates(result)["COMPENSATE"]
    assert comp["status"] == "ELIGIBLE"
    assert comp["simulation"]["reservation_state"] == "RESTOCKED"
    assert comp["simulation"]["stock"]["available"] == 5


def test_insufficient_stock_only_compensates():
    snap = fixture(1, None)
    stock = snap["data"]["stores"]["inventory"]["facts"]["stock"]
    stock.update(available=0, sold=5)
    result = compare(snap)
    assert result["selected_plan_type"] == "COMPENSATE"
    assert "FORWARD_PRECONDITION_FAILED" in codes(candidates(result)["RESUME_FORWARD"])


def test_objective_uses_measured_history_when_sufficient():
    actions = [{"action": "CONFIRM_ORDER", "mode": "DOMAIN_WRITE"}]
    actual = objective("RESUME_FORWARD", actions, POLICY,
                       {"CONFIRM_ORDER": {"samples": 10, "successes": 8, "avg_success_ms": 100}})
    assert actual["estimated_ms"] == 100
    assert actual["factors"]["failure"] == pytest.approx(.2)
    assert actual["score"] == pytest.approx(.35*.01+.30*.20+.20*.30+.15*.2)
    assert actual["data_sufficiency"] == "observed"


def test_recheck_exhaustion():
    snap = fixture(3, "CONFIRM_ORDER")
    snap["data"]["control"]["jobs"][0]["rechecks"] = 4
    assert compare(snap)["selected_plan_type"] == "MANUAL_REQUIRED"
