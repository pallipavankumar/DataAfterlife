"""Regression checks for read-only investigation and rehearsal."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.config import ROOT, STORES, load_settings
from app.insights import assess, frames, sandbox, watch
from app.main import create_app
from app.rehearsal import example, SCENARIOS
from app.services.commands import DomainRejected
from test_planner import fixture


def item(**changes):
    return dict(dict(saga_id="A", state="RUNNING", incident_id=None, customer="private",
                     deadline=datetime.now(timezone.utc)+timedelta(minutes=5), sku="TEST",
                     quantity=1, amount=12345, captured=12345, refunded=0, order_state="PENDING",
                     order_amount=12345, payment_state="CAPTURED", captures=1, refunds=0,
                     payment_amount=12345, held=1, reservation_state="HELD"), **changes)


def test_normal_intermediate_states_are_quiet():
    assert not assess(item(), datetime.now(timezone.utc))["issues"]
    complete = item(state="COMPLETED", order_state="CONFIRMED", reservation_state="COMMITTED", held=0)
    assert not assess(complete, datetime.now(timezone.utc))["issues"]
    refunded = item(state="COMPENSATED", order_state="CANCELLED", payment_state="REFUNDED",
                    reservation_state="RELEASED", refunds=1, refunded=12345, held=0)
    assert not assess(refunded, datetime.now(timezone.utc))["issues"]


def test_watch_skips_changes_and_counts_customers_once(monkeypatch):
    a = item(incident_id="X")
    b = item(saga_id="B", captures=2, captured=24690)
    c = item(saga_id="C", order_state=None)
    first = {"A":a,"B":b,"C":c}
    second = dict(first, C=dict(c, held=2))
    monkeypatch.setattr("app.insights._batch",MagicMock(side_effect=[(first, True),(second, True)]))
    scan = watch({})
    assert scan["changing"] == 1 and scan["checked"] == 2 and scan["more"]
    assert scan["customers"] == 1 and scan["exposure_minor"] == 37035 and scan["held"] == 2
    assert scan["items"][0]["saga_id"] == "B"
    assert "private" not in str(scan)


def test_alert_deadline_and_orphans():
    a = assess(item(order_state=None),datetime.now(timezone.utc)+timedelta(hours=2))
    assert a["overdue"] and "Stock held without an order" in a["issues"]
    assert "Captured payment without confirmed order" in a["issues"]


def test_replay_orders_markers_and_never_recaptures():
    receipt = dict(command_id="p", at=2, action="CAPTURE_PAYMENT", service="payment",
                   state="CAPTURED", matched=True, amount="12345")
    failure = dict(at=3, action="CAPTURE_PAYMENT", service="payment", outcome="UNKNOWN")
    refund = dict(receipt, command_id="r", action="REFUND_PAYMENT", at=4, state="REFUNDED")
    out = frames([failure, receipt, receipt, refund])
    assert len(out) == 3 and out[1]["outcome"] == "UNKNOWN"
    assert out[1]["captured_minor"] == out[2]["refunded_minor"] == 12345
    assert out[1]["refunded_minor"] == 0 and out[-1]["payment_state"] == "REFUNDED"
    with pytest.raises(DomainRejected):
        frames([dict(receipt, matched=False)])


@pytest.mark.parametrize("variant", SCENARIOS)
def test_sandbox_is_non_executable_and_immutable(variant):
    snap = fixture()
    original = deepcopy(snap)
    result = sandbox(snap, variant)
    assert snap == original
    assert result["before"]["net_payment_minor"] == 12345
    assert len(result["candidates"]) == 5
    assert "plan_id" not in str(result) and "customer_id" not in str(result)
    assert "command_id" not in str(result) and "snapshot_hash" not in str(result)
    if variant == "payment_offline":
        assert result["selected"] == "WAIT_AND_RECHECK"
    if variant == "deadline":
        assert result["selected"] == "MANUAL_REQUIRED"


def test_example_is_generated_from_current_planner():
    examples = json.loads((ROOT/"frontend/src/rehearsal.json").read_text(encoding="utf8"))
    assert examples == {code:example(code) for code in ("F6","F2")}
    for key, decision, final in [("F6","COMPENSATE","CANCELLED"),("F2","RESUME_FORWARD","CONFIRMED")]:
        case = examples[key]
        assert case["variants"]["baseline"]["selected"] == decision
        assert case["alert"]["exposure_minor"] == 249900
        assert case["frames"][-1]["order_state"] == final
        assert case["frames"][-1]["held"] == 0
        assert case["frames"][-1]["captured_minor"] == 249900
        assert case["frames"][-1]["refunded_minor"] == (249900 if key == "F6" else 0)


def test_invalid_requests_and_outage_do_not_produce_fake_metrics():
    engines = {n:MagicMock() for n in STORES}
    engines["control"].connect.side_effect = OperationalError("SELECT",{},Exception("sensitive"))
    with TestClient(create_app(load_settings(), engines)) as client:
        url = f"/api/v1/incidents/{uuid4()}/sandbox"
        assert client.get(url+"?scenario=write").status_code == 422
        assert client.get("/api/v1/watch?offset=-1").status_code == 422
        assert client.post(url).status_code == 405
        for route in (url,"/api/v1/watch",f"/api/v1/sagas/{uuid4()}/replay"):
            response = client.get(route)
            assert response.status_code == 503
            assert "sensitive" not in response.text
    assert not any(e.begin.called for e in engines.values())

