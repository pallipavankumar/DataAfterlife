"""Durable checkout intent and read-only saga/timeline projections."""
import json
import logging
from uuid import UUID, uuid4, uuid5
from sqlalchemy import text
from app.services.commands import Command, DomainRejected, command_id, stable_hash
from app.services.order import OrderService
from app.services.inventory import InventoryService
from app.services.payment import PaymentService
from app.faults import lock_checkout_key, bind_fault
from app.dependency import CHECKOUT_NODES, CHECKOUT_GRAPH

STEPS = tuple((name, CHECKOUT_NODES[name]) for name in CHECKOUT_GRAPH.order())
logger = logging.getLogger(__name__)


def workflow_commands(saga_id: UUID, frozen: dict) -> list[tuple[str, Command]]:
    order = {"order_id": frozen["order_id"], "customer_id": frozen["customer_id"],
             "sku": frozen["sku"], "quantity": frozen["quantity"], "unit_price_minor": frozen["unit_price_minor"],
             "amount_minor": frozen["amount_minor"]}
    stock = {"sku": frozen["sku"], "quantity": frozen["quantity"]}
    return [
        ("order", Command(saga_id, "CREATE_ORDER", order)),
        ("inventory", Command(saga_id, "RESERVE_STOCK", stock)),
        ("payment", Command(saga_id, "CAPTURE_PAYMENT", {"amount_minor": frozen["amount_minor"]})),
        ("order", Command(saga_id, "CONFIRM_ORDER", {"order_id": frozen["order_id"]}, 0)),
        ("inventory", Command(saga_id, "COMMIT_STOCK", stock, 0)),
    ]


def _existing(conn, key):
    return conn.execute(text(
        "SELECT saga_id,order_id,state,request_hash FROM sagas WHERE idempotency_key=:key"
    ), {"key": key}).mappings().one_or_none()


def _accepted(row, digest, duplicate):
    if row["request_hash"] != digest:
        raise DomainRejected("IDEMPOTENCY_KEY_CONFLICT")
    return {"saga_id": row["saga_id"], "order_id": row["order_id"], "state": row["state"],
            "duplicate": duplicate}


def _event(conn, saga_id, service, operation, outcome, payload, latency=None, error=None, event_id=None):
    conn.execute(text(
        "INSERT INTO events (event_id,saga_id,service,operation,latency_ms,outcome,error_code,payload) "
        "VALUES (:event,:saga,:service,:operation,:latency,:outcome,:error,CAST(:payload AS jsonb)) "
        "ON CONFLICT (event_id) DO NOTHING"
    ), {"event": event_id or uuid4(), "saga": saga_id, "service": service, "operation": operation,
        "latency": latency, "outcome": outcome, "error": error, "payload": json.dumps(payload, default=str)})


class Coordinator:
    def __init__(self, engines):
        self.engines = engines
        self.control = engines["control"]
        self.services = {"order": OrderService(engines["order"]),
                         "inventory": InventoryService(engines["inventory"]),
                         "payment": PaymentService(engines["payment"])}

    def submit(self, request) -> tuple[dict, bool]:
        """A unique key plus immutable payload hash defines one logical checkout."""
        key = request.idempotency_key
        request_fields = request.model_dump(exclude={"idempotency_key"})
        digest = stable_hash(request_fields)
        # Fast duplicate path does not depend on current product price or stock.
        with self.control.connect() as conn:
            previous = _existing(conn, key)
            if previous is not None:
                return _accepted(previous, digest, True), False
            actor = conn.execute(text(
                "SELECT role FROM demo_actors WHERE actor_id=:actor"
            ), {"actor": request.customer_id}).scalar_one_or_none()
            if actor != "customer":
                raise DomainRejected("UNKNOWN_DEMO_CUSTOMER")
        with self.engines["order"].connect() as conn:
            price = conn.execute(text(
                "SELECT price_minor FROM products WHERE sku=:sku AND active"
            ), {"sku": request.sku}).scalar_one_or_none()
        if price is None:
            raise DomainRejected("UNKNOWN_SKU")
        amount = price * request.quantity
        if amount > 2**63 - 1:
            raise DomainRejected("ORDER_AMOUNT_TOO_LARGE")
        saga, order = uuid4(), uuid4()
        frozen = {**request_fields, "order_id": str(order), "unit_price_minor": price,
                  "amount_minor": amount}
        with self.control.begin() as conn:
            lock_checkout_key(conn, key)
            row = conn.execute(text(
                "INSERT INTO sagas (saga_id,order_id,idempotency_key,request_hash,request_json,state,deadline) "
                "VALUES (:saga,:order,:key,:hash,CAST(:request AS jsonb),'RECEIVED',now()+interval '60 seconds') "
                "ON CONFLICT (idempotency_key) DO NOTHING RETURNING saga_id,order_id,state,request_hash"
            ), {"saga": saga, "order": order, "key": key, "hash": digest,
                "request": json.dumps(frozen)}).mappings().one_or_none()
            if row is None:
                # PostgreSQL's unique key waits for the competing transaction.
                # In READ COMMITTED the next statement then sees the winner.
                return _accepted(_existing(conn, key), digest, True), False
            for step, service in STEPS:
                conn.execute(text(
                    "INSERT INTO saga_steps (step_id,saga_id,step_name,command_id,state) "
                    "VALUES (:step,:saga,:name,:command,'PENDING')"
                ), {"step": uuid5(saga, step), "saga": saga, "name": step, "command": command_id(saga, step)})
            _event(conn, saga, "control", "CHECKOUT_RECEIVED", "SUCCEEDED",
                   {"state": "RECEIVED", "amount_minor": amount, "sku": request.sku, "quantity": request.quantity})
            bind_fault(conn, key, saga)
            conn.execute(text(
                "INSERT INTO jobs (job_id,saga_id,status) VALUES (:job,:saga,'PENDING')"
            ), {"job": uuid4(), "saga": saga})
            return _accepted(row, digest, False), True

    def run_new(self, saga_id: UUID) -> None:
        """Compatibility helper for tests; claims the durable job rather than direct execution."""
        from app.worker import Worker
        Worker(self).process_one(saga_id)

    def detail(self, saga_id):
        with self.control.connect() as conn:
            row = conn.execute(text(
                "SELECT saga_id,order_id,state,version,created_at,updated_at,deadline,request_json "
                "FROM sagas WHERE saga_id=:saga"
            ), {"saga": saga_id}).mappings().one_or_none()
            if row is None:
                raise DomainRejected("SAGA_NOT_FOUND")
            rows = conn.execute(text(
                "SELECT step_name,command_id,state,attempt_count,last_error,updated_at "
                "FROM saga_steps WHERE saga_id=:saga"
            ), {"saga": saga_id}).mappings().all()
            verification = conn.execute(text(
                "SELECT payload FROM events WHERE saga_id=:saga AND operation IN ('VERIFY_CHECKOUT','VERIFY_COMPENSATION') "
                "ORDER BY observed_at DESC LIMIT 1"
            ), {"saga": saga_id}).scalar_one_or_none()
            incident = conn.execute(text(
                "SELECT incident_id FROM incidents WHERE saga_id=:saga ORDER BY detected_at DESC LIMIT 1"
            ), {"saga": saga_id}).scalar_one_or_none()
        steps = sorted([dict(r) for r in rows], key=lambda r: [name for name, _ in STEPS].index(r["step_name"]))
        result = dict(row)
        frozen = result.pop("request_json")
        result.update(sku=frozen["sku"], quantity=frozen["quantity"], amount_minor=frozen["amount_minor"],
                      correlation_id=saga_id, current_step=next((s["step_name"] for s in steps
                      if s["state"] != "SUCCEEDED"), None) if result["state"] not in ("COMPLETED","COMPENSATED") else None, steps=steps, verification=verification,
                      incident_id=incident)
        return result

    def timeline(self, saga_id):
        with self.control.connect() as conn:
            if conn.execute(text("SELECT saga_id FROM sagas WHERE saga_id=:saga"),
                            {"saga": saga_id}).scalar_one_or_none() is None:
                raise DomainRejected("SAGA_NOT_FOUND")
            rows = conn.execute(text(
                "SELECT event_id,service,operation,observed_at,latency_ms,outcome,error_code,payload "
                "FROM events WHERE saga_id=:saga ORDER BY observed_at,event_id"
            ), {"saga": saga_id}).mappings().all()
            attempts = conn.execute(text(
                "SELECT a.attempt_id,s.step_name,s.command_id,a.started_at,a.finished_at,a.outcome,"
                "a.latency_ms,a.evidence FROM step_attempts a JOIN saga_steps s ON s.step_id=a.step_id "
                "WHERE s.saga_id=:saga ORDER BY a.started_at,a.attempt_id"
            ), {"saga": saga_id}).mappings().all()
        return {"saga_id": saga_id, "events": [dict(row) for row in rows],
                "attempts": [dict(row) for row in attempts]}
