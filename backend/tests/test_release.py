"""Offline release acceptance: synthetic test fixtures only; no database mutation."""
from dataclasses import asdict
from uuid import uuid4
from unittest.mock import MagicMock
from fastapi.testclient import TestClient
from app.config import STORES, load_settings
from app.main import create_app
from app.experiments.design import workload, workload_hash, strategy_order
from app.experiments.reports import build_report, write_report
from app.release import validate_report, validate_exports, eligible_report, evidence_summary, release_evidence


def fixture_report():
    strategies = ["fixed_retry", "fixed_saga", "proposed"]
    scenarios = ["F6"]
    cases = workload(42, 1, scenarios)
    manifest = {"experiment_id": str(uuid4()), "seed": 42, "repeats": 1,
                "strategies": strategies, "scenarios": scenarios,
                "workload": [[asdict(c) for c in b] for b in cases],
                "workload_hash": workload_hash(cases), "strategy_order": [strategy_order(42, 0, strategies)],
                "warmup_seconds": 0}
    rows, batches = [], []
    for strategy in strategies:
        batches.append({"repeat": 0, "strategy": strategy, "model_samples": 0, "warnings": 0})
        for c in cases[0]:
            healthy = c.scenario == "H0"
            verified = healthy or strategy != "fixed_retry"
            state = "COMPLETED" if healthy else "COMPENSATED" if verified else "MANUAL_REQUIRED"
            rows.append({"strategy": strategy, "case_id": c.case_id, "scenario": c.scenario, "repeat": c.repeat,
                         "quantity": c.quantity, "amount_minor": c.quantity*c.price_minor, "fault_count": c.fault_count,
                         "saga_id": str(uuid4()), "fault_observed": not healthy, "verified": verified,
                         "incident_status": None if healthy else "RESOLVED" if verified else "OPEN",
                         "final_state": state, "verification": "PASS" if verified else "UNKNOWN",
                         "stored_verification": "PASS" if verified else None, "duplicate_effects": 0,
                         "refund_minor": 0, "cancelled": state == "COMPENSATED", "policy_cost": .3,
                         "stock_hold_ms": 50, "detection_ms": None if healthy else 10,
                         "recovery_ms": 100 if verified and not healthy else None, "decision_ms": 1,
                         "decision_count": 1, "checkout_ms": 100 if verified else None, "chosen_plan": None})
    return build_report(manifest, rows, batches, "COMPLETED")


def test_release_recomputes_paired_report(tmp_path):
    report = fixture_report()
    assert validate_report(report) == []
    path = write_report(report, tmp_path)
    assert validate_exports(path, report) == []
    selected, excluded = eligible_report(tmp_path)
    b = evidence_summary(selected)
    assert excluded == 0 and b["measured_cases"] == 6 and b["proposed_verified"] == 1
    assert b["protocol_checks_pass"] and not b["research_configuration"]
    assert b["healthy_verified"] == 3 and b["model_windows"] == 0


def test_release_excludes_missing_duplicate_and_wrong_workloads():
    report = fixture_report()
    report["rows"][0]["quantity"] += 1
    assert any("parameters" in s for s in validate_report(report))
    report = fixture_report()
    report["rows"].append(report["rows"][0].copy())
    assert any("duplicate" in s.lower() for s in validate_report(report))
    report = fixture_report()
    report["status"] = "INTERRUPTED"
    assert "Experiment is incomplete." in validate_report(report)


def test_release_does_not_accept_false_pass_or_aggregate():
    report = fixture_report()
    next(r for r in report["rows"] if not r["verified"])["verified"] = True
    assert any("label disagrees" in s for s in validate_report(report))
    report = fixture_report()
    report["strategies"][0]["verified"] = 99
    assert any("aggregates" in s for s in validate_report(report))


def test_release_excludes_inconsistent_csv_and_missing_reports(tmp_path):
    report = fixture_report()
    path = write_report(report, tmp_path)
    (path/"cases.csv").write_text("wrong\nwrong",encoding="utf-8")
    assert any("cases.csv" in s for s in validate_exports(path, report))
    assert eligible_report(tmp_path) == (None, 1)
    missing = release_evidence(tmp_path)
    assert missing["benchmark"] is None and not missing["model_integrity"] and not missing["dashboard_bundle"]


def test_observed_failures_remain_visible():
    report = fixture_report()
    report["rows"][0]["duplicate_effects"] = 1
    assert not evidence_summary(report)["protocol_checks_pass"]


def test_evidence_route_does_not_connect_or_mutate_database(monkeypatch,tmp_path):
    monkeypatch.setattr("app.main.release_evidence", lambda: release_evidence(tmp_path))
    engines = {n: MagicMock() for n in STORES}
    with TestClient(create_app(load_settings(), engines)) as client:
        result = client.get("/api/v1/release/evidence")
        assert result.status_code == 200
        assert result.json()["benchmark"] is None
        assert client.post("/api/v1/release/evidence").status_code == 405
        assert all(not e.connect.called and not e.begin.called for e in engines.values())
def test_report_prints_pilot_and_missing_evidence(tmp_path):
    from app.research_report import render
    empty = release_evidence(tmp_path)
    assert "No completed consistent three-strategy" in render(empty)
    report = fixture_report()
    empty["benchmark"] = evidence_summary(report)
    html = render(empty)
    assert "Pilot only" in html and "1/1 (100.0%)" in html and "0/1 (0.0%)" in html
    assert "production forecasting" not in html  # No model artifact in this fixture
    assert "Source SHA-256 at run time" in html
