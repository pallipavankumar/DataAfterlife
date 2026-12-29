"""Build deterministic examples for the offline Faculty demo with the actual planner."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from uuid import UUID

from app.config import ROOT
from app.coordinator import workflow_commands
from app.dependency import analyze_checkout
from app.insights import frames, sandbox, assess
from app.planner import _forward_effect
from app.seed import POLICY
from app.snapshot import json_copy

SCENARIOS = ("baseline", "no_compensation", "deadline", "payment_offline")


def example(code):
    failed = "CONFIRM_ORDER" if code == "F6" else "CAPTURE_PAYMENT"
    saga = UUID(int=6 if code == "F6" else 2)
    p = dict(order_id=str(UUID(int=10)), customer_id="demo-c001", sku="HEADSET-01",
             quantity=1, unit_price_minor=249900, amount_minor=249900)
    facts = dict(order=None, items=[], product={"active": True}, reservations=[],
                 stock=dict(available=40, reserved=0, sold=0, initial_total=40, version=0),
                 payment=None, ledger=[])
    steps, receipts = [], {}
    start = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    events = [dict(at=start, service="control", action="CHECKOUT_RECEIVED", outcome="RECEIVED")]
    commands = workflow_commands(saga, p)
    for i, (service, cmd) in enumerate(commands):
        action = cmd.action
        state = "SUCCEEDED" if i < 3 else "PENDING"
        if action == failed:
            state = "FAILED" if code == "F6" else "UNKNOWN"
        steps.append(dict(step_name=action, command_id=str(cmd.id), state=state, attempt_count=int(state != "PENDING")))
        receipts[action] = dict(status="NOT_FOUND")
        if i >= 3:
            continue
        _forward_effect(facts, action, saga, p)
        if service == "order":
            effect = dict(facts["order"])
            effect.pop("customer_id")
        elif service == "inventory":
            effect = dict(facts["reservations"][0])
            effect["quantity"] = effect.pop("qty")
        else:
            effect = dict(facts["payment"], mode="MOCK")
        receipts[action] = dict(status="APPLIED", receipt=dict(result=effect))
        events.append(dict(at=start+timedelta(seconds=i+1), service=service, action=action,
                           state=effect["state"], matched=True, command_id=str(cmd.id),
                           amount=effect.get("amount_minor"), qty=effect.get("quantity")))
    events.append(dict(at=start+timedelta(seconds=4), service="control", action=failed,
                       outcome="FAILED" if code == "F6" else "UNKNOWN",
                       detail="POLICY_REJECTED" if code == "F6" else "ACKNOWLEDGEMENT_LOST"))
    stores = {}
    for name, keys in (("order", ("order", "items", "product")), ("inventory", ("stock", "reservations")),
                       ("payment", ("payment", "ledger"))):
        stores[name] = dict(status="READY", facts={k: facts[k] for k in keys},
                            receipts={c.action: receipts[c.action] for s, c in commands if s == name})
    snap = dict(snapshot_stable=True, data=dict(stores=deepcopy(stores), control=dict(
        saga=dict(saga_id=str(saga), state="WAITING", deadline_expired=False, request_json=p),
        incident=dict(status="WAITING"), policy=dict(settings=deepcopy(POLICY)),
        steps=steps, jobs=[])))
    alert = assess(dict(saga_id=saga, incident_id="example", sku=p["sku"], state="WAITING",
                        deadline=start+timedelta(seconds=60), order_state="PENDING", order_amount=249900,
                        payment_state="CAPTURED", payment_amount=249900, held=1, amount=249900,
                        captured=249900, refunded=0, captures=1, refunds=0), events[-1]["at"])
    if code == "F6":
        for i, (service, action, state) in enumerate([
            ("payment", "REFUND_PAYMENT", "REFUNDED"), ("inventory", "RELEASE_STOCK", "RELEASED"),
            ("order", "CANCEL_ORDER", "CANCELLED")
        ]):
            events.append(dict(at=start+timedelta(seconds=5+i), service=service, action=action,
                               state=state, matched=True, command_id=action, amount=249900, qty=1))
    else:
        events.append(dict(at=start+timedelta(seconds=5), service="control",
                           action="RECONCILED_APPLIED", outcome="SUCCEEDED", detail=failed))
        for i, (service, cmd) in enumerate(commands[3:]):
            _forward_effect(facts, cmd.action, saga, p)
            events.append(dict(at=start+timedelta(seconds=6+i), service=service, action=cmd.action,
                               state="CONFIRMED" if i == 0 else "COMMITTED", matched=True,
                               command_id=str(cmd.id), qty=1))
    # Always project from the incident, independently of the illustrative recovery frames.
    variants = {}
    for scenario in SCENARIOS:
        result = sandbox(snap, scenario)
        result.pop("observed_at")
        variants[scenario] = result
    graph = analyze_checkout(saga, p, {s["step_name"]: s["state"] for s in steps}, failed)
    return json_copy(dict(graph=graph, alert=alert, frames=frames(events), variants=variants))


if __name__ == "__main__":
    path = ROOT / "frontend/src/rehearsal.json"
    path.write_text(json.dumps({code: example(code) for code in ("F6", "F2")}, indent=2)+"\n", encoding="utf8")

