from uuid import uuid4
from unittest.mock import MagicMock
import pytest
from pydantic import ValidationError
from app.coordinator import workflow_commands, STEPS, _accepted
from app.schemas import CheckoutRequest
from app.services.commands import Command, DomainRejected, stable_hash
from app.services.payment import PaymentService
from app.verification import evaluate


@pytest.fixture
def frozen():
    return {"order_id": str(uuid4()), "customer_id": "demo-c001", "sku": "PHONE-01",
            "quantity": 2, "unit_price_minor": 1500000, "amount_minor": 3000000}


def test_checkout_request_rejects_client_price():
    with pytest.raises(ValidationError):
        CheckoutRequest(customer_id="demo-c001", sku="PHONE-01", quantity=1,
                        idempotency_key="test", amount_minor=1)


@pytest.mark.parametrize("qty", [0, -1, 1.5, True, "2", 1001])
def test_checkout_quantity_strict(qty):
    with pytest.raises(ValidationError):
        CheckoutRequest(customer_id="demo-c001", sku="PHONE-01", quantity=qty, idempotency_key="test")


def test_stable_command_ids_and_order(frozen):
    saga = uuid4()
    sequence = workflow_commands(saga, frozen)
    assert [(cmd.action, service) for service, cmd in sequence] == list(STEPS)
    assert len({cmd.id for _, cmd in sequence}) == 5
    assert [cmd.id for _, cmd in sequence] == [cmd.id for _, cmd in workflow_commands(saga, frozen)]
    assert sequence[2][1].payload == {"amount_minor": frozen["amount_minor"]}
    assert sequence[3][1].expected_version == 0
    assert sequence[4][1].expected_version == 0


def test_hash_canonical_and_conflict():
    assert stable_hash({"a": 1, "b": 2}) == stable_hash({"b": 2, "a": 1})
    saga = uuid4()
    first = Command(saga, "CAPTURE_PAYMENT", {"amount_minor": 100})
    other = Command(saga, "CAPTURE_PAYMENT", {"amount_minor": 200})
    assert first.id == other.id
    assert first.request_hash != other.request_hash
    row = {"saga_id": saga, "order_id": uuid4(), "state": "RECEIVED", "request_hash": first.request_hash}
    assert _accepted(row, first.request_hash, True)["duplicate"]
    with pytest.raises(DomainRejected, match="IDEMPOTENCY_KEY_CONFLICT"):
        _accepted(row, other.request_hash, True)


def test_command_replay_reads_receipt_without_effect():
    command = Command(uuid4(), "CAPTURE_PAYMENT", {"amount_minor": 100})
    engine = MagicMock()
    conn = engine.begin.return_value.__enter__.return_value
    effect = {"state": "CAPTURED", "amount_minor": 100}
    conn.execute.return_value.mappings.return_value.one_or_none.return_value = {
        "saga_id": command.saga_id, "action": command.action,
        "request_hash": command.request_hash, "result_json": effect,
    }
    service = PaymentService(engine)
    service.apply = MagicMock()
    assert service.execute(command) == {"status": "ALREADY_APPLIED", "receipt": effect}
    service.apply.assert_not_called()
    # Only command serialization + receipt lookup, never ledger or outbox inserts.
    assert conn.execute.call_count == 3
    with pytest.raises(DomainRejected, match="COMMAND_PAYLOAD_CONFLICT"):
        service.execute(Command(command.saga_id, command.action, {"amount_minor": 200}))


def good_facts(frozen):
    return {
        "order": {"order_id": frozen["order_id"], "customer_id": frozen["customer_id"],
                  "state": "CONFIRMED", "amount_minor": frozen["amount_minor"]},
        "items": [{"sku": frozen["sku"], "qty": frozen["quantity"],
                   "unit_price_minor": frozen["unit_price_minor"]}],
        "reservations": [{"sku": frozen["sku"], "qty": frozen["quantity"], "state": "COMMITTED"}],
        "stock": {"available": 22, "reserved": 0, "sold": 2, "initial_total": 24},
        "payment": {"state": "CAPTURED", "amount_minor": frozen["amount_minor"]},
        "ledger": [{"type": "CAPTURE", "amount_minor": frozen["amount_minor"]}],
    }


def test_verifier_requires_complete_facts_and_receipts(frozen):
    facts = good_facts(frozen)
    assert evaluate(frozen, facts, True, True)["result"] == "PASS"
    assert evaluate(frozen, facts, False, True)["result"] == "FAIL"
    assert evaluate(frozen, facts, True, False)["result"] == "FAIL"
    assert evaluate(frozen, {}, False, False)["result"] == "FAIL"


@pytest.mark.parametrize("field,change", [
    ("order", {"state": "PENDING"}),
    ("reservations", {"state": "HELD"}),
    ("stock", {"available": -1}),
    ("payment", {"amount_minor": 5}),
])
def test_verifier_rejects_inconsistent_store(frozen, field, change):
    facts = good_facts(frozen)
    if field == "reservations":
        facts[field][0].update(change)
    else:
        facts[field].update(change)
    assert evaluate(frozen, facts, True, True)["result"] == "FAIL"


def test_verifier_rejects_duplicate_capture(frozen):
    facts = good_facts(frozen)
    facts["ledger"].append(facts["ledger"][0].copy())
    assert evaluate(frozen, facts, True, True)["result"] == "FAIL"


def test_verifier_rejects_extra_reservation(frozen):
    facts = good_facts(frozen)
    facts["reservations"].append({"sku": "OTHER", "qty": 1, "state": "HELD"})
    assert evaluate(frozen, facts, True, True)["result"] == "FAIL"
