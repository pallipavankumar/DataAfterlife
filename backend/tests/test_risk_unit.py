from dataclasses import replace
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock
from uuid import uuid4
import math
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from app.config import load_settings, STORES
from app.dependency import DependencyGraph, InvalidGraph, CHECKOUT_GRAPH, analyze_checkout, CHECKOUT_NODES
from app.risk import RiskPolicy, RiskWeights, DEFAULT_WEIGHTS, calculate_risk, tier, assess, impact_and_uncertainty
from app.main import create_app


def policy():
    return RiskPolicy(amount_threshold_minor=1500000, sla_ms=10000, risk_weights=DEFAULT_WEIGHTS)


def test_blast_radius_and_reverse_order():
    assert CHECKOUT_GRAPH.affected("CONFIRM_ORDER") == ["CONFIRM_ORDER", "COMMIT_STOCK"]
    assert CHECKOUT_GRAPH.affected("CAPTURE_PAYMENT") == ["CAPTURE_PAYMENT", "CONFIRM_ORDER", "COMMIT_STOCK"]
    assert CHECKOUT_GRAPH.reverse_candidates({"CREATE_ORDER", "RESERVE_STOCK", "CAPTURE_PAYMENT"}) == [
        "CAPTURE_PAYMENT", "RESERVE_STOCK", "CREATE_ORDER"
    ]


def test_branching_graph_reachability():
    graph = DependencyGraph({"a": "order", "b": "payment", "c": "inventory", "d": "order", "e": "payment"},
                            (("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")))
    assert set(graph.affected("b")) == {"b", "d"}
    assert set(graph.affected("a")) == {"a", "b", "c", "d"}
    assert graph.affected("e") == ["e"]


@pytest.mark.parametrize("edges", [(("a", "b"), ("b", "a")), (("a", "a"),), (("a", "missing"),)])
def test_invalid_graph_rejected(edges):
    with pytest.raises(InvalidGraph):
        DependencyGraph({"a": "order", "b": "payment"}, edges)


def test_graph_unknown_failed_node_rejected():
    with pytest.raises(InvalidGraph):
        CHECKOUT_GRAPH.affected("MISSING_STEP")


def test_srs_worked_risk_example():
    result = calculate_risk(policy=policy(), amount_minor=1500000, elapsed_ms=7000,
                            impact=1, affected_count=2, total_steps=5, uncertainty=0.5)
    assert result["risk_score"] == 77.5
    assert result["risk_tier"] == "HIGH"
    assert result["contributions"] == {
        "amount": 25, "sla": 14, "impact": 25, "dependency": 6, "uncertainty": 7.5
    }


def test_score_bounds_and_saturation():
    maximum = calculate_risk(policy=policy(), amount_minor=99999999, elapsed_ms=999999,
                             impact=1, affected_count=5, total_steps=5, uncertainty=1)
    minimum = calculate_risk(policy=policy(), amount_minor=0, elapsed_ms=0,
                             impact=0, affected_count=0, total_steps=5, uncertainty=0)
    assert maximum["risk_score"] == 100
    assert minimum["risk_score"] == 0


@pytest.mark.parametrize("score,expected", [(0, "LOW"), (39.99, "LOW"), (40, "MEDIUM"),
                                             (69.99, "MEDIUM"), (70, "HIGH"), (100, "HIGH")])
def test_tier_boundary(score, expected):
    assert tier(score) == expected


@pytest.mark.parametrize("change", [{"amount": 0.5}, {"impact": -0.2}, {"sla": math.nan},
                                      {"uncertainty": math.inf}, {"extra": 0}])
def test_invalid_weights_rejected(change):
    with pytest.raises(ValidationError):
        RiskWeights(**{**DEFAULT_WEIGHTS, **change})


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        calculate_risk(policy=policy(), amount_minor=0, elapsed_ms=0,
                       impact=1, affected_count=6, total_steps=5, uncertainty=0)


def test_graph_links_records_and_preserves_uncertainty():
    saga = uuid4()
    frozen = {"order_id": str(uuid4()), "sku": "PHONE-01", "amount_minor": 1500000}
    states = {"CREATE_ORDER": "SUCCEEDED", "RESERVE_STOCK": "SUCCEEDED",
              "CAPTURE_PAYMENT": "SUCCEEDED", "CONFIRM_ORDER": "UNKNOWN", "COMMIT_STOCK": "PENDING"}
    graph = analyze_checkout(saga, frozen, states, "CONFIRM_ORDER")
    assert graph["affected_steps"] == ["CONFIRM_ORDER", "COMMIT_STOCK"]
    assert graph["affected_count"] == 2 and graph["affected_fraction"] == 0.4
    assert {r["service"] for r in graph["affected_record_refs"]} == {"order", "inventory"}
    assert all(r["evidence"] == "expected_identity_only" for r in graph["affected_record_refs"])
    now = datetime.now(timezone.utc)
    assessment = assess(policy=policy(), policy_version="v1", frozen=frozen,
                        started_at=now-timedelta(seconds=7), assessed_at=now, graph=graph,
                        states=states, failed_step="CONFIRM_ORDER", error_code="DB_TIMEOUT")
    assert assessment["risk_score"] == 77.5
    assert assessment["evidence"]["impact"] == 1
    assert assessment["evidence"]["uncertainty"] == 0.5
    assert assessment["policy_version"] == "v1"
    # Verification is cross-store, so use a conservative whole-workflow radius.
    assert analyze_checkout(saga, frozen, states, "VERIFY_CHECKOUT")["affected_count"] == 5


def test_impact_does_not_assume_mock_payment():
    states = {step: "PENDING" for step in CHECKOUT_NODES}
    states["CREATE_ORDER"] = "SUCCEEDED"
    states["RESERVE_STOCK"] = "FAILED"
    evidence = impact_and_uncertainty(states, "RESERVE_STOCK", "INSUFFICIENT_STOCK")
    assert evidence["impact"] == 0.5
    assert evidence["uncertainty"] == 0


def test_graph_rejects_missing_steps():
    with pytest.raises(InvalidGraph):
        analyze_checkout(uuid4(), {"order_id": str(uuid4()), "sku": "PHONE-01"},
                         {"CREATE_ORDER": "SUCCEEDED"}, "CREATE_ORDER")


def test_policy_change_requires_admin_token_and_valid_weights():
    settings = load_settings({"DEMO_MODE": "true", "DB_HOST": "127.0.0.1",
                             **{f"{name.upper()}_DB_PASSWORD": f"test-{name}" for name in STORES}})
    settings = replace(settings, admin_token="test-admin")
    engines = {name: MagicMock() for name in STORES}
    body = {**policy().model_dump(), "expected_policy_version": "v1"}
    with TestClient(create_app(settings, engines)) as client:
        assert client.post("/api/v1/admin/risk-policy", json=body).status_code == 403
        assert client.post("/api/v1/admin/risk-policy", json={**body, "risk_weights": {**DEFAULT_WEIGHTS, "amount": 0.5}},
                           headers={"X-Admin-Token": "test-admin"}).status_code == 422
    engines["control"].begin.assert_not_called()
