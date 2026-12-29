from dataclasses import replace
from unittest.mock import MagicMock
from uuid import uuid4
from fastapi.testclient import TestClient
import pytest
from app.config import load_settings, STORES
from app.faults import SCENARIOS, invoke, InjectedFault, WorkerInterrupted
from app.main import create_app
from app.schemas import FaultRequest
from app.services.commands import Command
from app.worker import retry_delay, classify_db_error, Worker
from sqlalchemy.exc import OperationalError


def test_bounded_exponential_backoff():
    assert [retry_delay(i) for i in range(1, 7)] == [1, 2, 4, 4, 4, 4]


@pytest.mark.parametrize("scenario", ["F1", "F3", "F4", "F5"])
def test_before_commit_fault_never_invokes_effect(scenario):
    step, mode, code = SCENARIOS[scenario]
    service = MagicMock()
    with pytest.raises(InjectedFault, match=code):
        invoke(service, Command(uuid4(), step, {}), 1, {"scenario": scenario, "mode": mode})
    service.execute.assert_not_called()


def test_lost_ack_injected_after_effect():
    service = MagicMock()
    command = Command(uuid4(), "CAPTURE_PAYMENT", {"amount_minor": 100})
    with pytest.raises(InjectedFault, match="ACK_LOST_AFTER_COMMIT"):
        invoke(service, command, 2, {"scenario": "F2", "mode": "LOST_ACK"})
    service.execute.assert_called_once_with(command, 2)


def test_controlled_worker_exit_after_commit():
    service = MagicMock()
    command = Command(uuid4(), "CAPTURE_PAYMENT", {"amount_minor": 100})
    with pytest.raises(WorkerInterrupted):
        invoke(service, command, 2, {"scenario": "F7", "mode": "CRASH_AFTER_COMMIT"})
    service.execute.assert_called_once_with(command, 2)


def test_db_error_taxonomy_and_unknown():
    class Deadlock(Exception):
        pgcode = "40P01"
    assert classify_db_error(OperationalError("query", {}, Deadlock())) == "DB_DEADLOCK"
    assert classify_db_error(OperationalError("query", {}, Exception("secret"))) == "DB_OUTCOME_UNKNOWN"


def test_fault_endpoint_admin_guard_without_db():
    settings = load_settings({"DEMO_MODE": "true", "DB_HOST": "127.0.0.1",
                             **{f"{s.upper()}_DB_PASSWORD": f"test-{s}" for s in STORES}})
    settings = replace(settings, admin_token="test-admin-token")
    engines = {name: MagicMock() for name in STORES}
    with TestClient(create_app(settings, engines)) as client:
        body = {"idempotency_key": "test-fault", "scenario": "F2", "count": 1}
        assert client.post("/api/v1/admin/faults", json=body).status_code == 403
        assert client.post("/api/v1/admin/faults", json=body,
                           headers={"X-Admin-Token": "wrong"}).status_code == 403
        assert client.post("/api/v1/admin/faults", json={**body, "scenario": "INJECT_SQL"},
                           headers={"X-Admin-Token": "test-admin-token"}).status_code == 422
    engines["control"].begin.assert_not_called()


@pytest.mark.parametrize("field,value", [("count", 4), ("ttl_s", 121), ("scenario", "F99")])
def test_fault_input_bounds(field, value):
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        FaultRequest(**{**{"idempotency_key": "fault-test", "scenario": "F1"}, field: value})
