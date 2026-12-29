"""Read-only, versioned cross-store snapshots. Never call service write methods."""
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from uuid import UUID
import json
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.coordinator import workflow_commands
from app.risk_store import active_policy
from app.services.commands import DomainRejected, stable_hash


def _json_default(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Unsupported snapshot type: {type(value).__name__}")


def json_copy(value):
    return json.loads(json.dumps(value, default=_json_default, sort_keys=True))


@contextmanager
def readonly(engine):
    # PostgreSQL enforces this even if a future query accidentally attempts a write.
    with engine.connect() as conn:
        with conn.begin():
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            yield conn


def row(conn, sql, params):
    value = conn.execute(text(sql), params).mappings().one_or_none()
    return dict(value) if value is not None else None


def rows(conn, sql, params):
    return [dict(value) for value in conn.execute(text(sql), params).mappings().all()]


def read_control(engine, incident_id: UUID):
    with readonly(engine) as conn:
        incident = row(conn, """
SELECT incident_id,saga_id,status,failed_step,error_type,detected_at,resolved_at
FROM incidents WHERE incident_id=:incident
""", {"incident": incident_id})
        if incident is None:
            raise DomainRejected("INCIDENT_NOT_FOUND")
        saga = row(conn, """
SELECT saga_id,order_id,request_json,state,version,deadline,
       deadline<=clock_timestamp() AS deadline_expired
FROM sagas WHERE saga_id=:saga
""", {"saga": incident["saga_id"]})
        if saga is None:
            raise DomainRejected("SAGA_NOT_FOUND")
        steps = rows(conn, """
SELECT step_name,state,command_id,attempt_count,last_error
FROM saga_steps WHERE saga_id=:saga ORDER BY step_name
""", {"saga": saga["saga_id"]})
        jobs = rows(conn, """
SELECT job_id,status,fencing_token,rechecks,due_at,lease_until
FROM jobs WHERE saga_id=:saga ORDER BY created_at,job_id
""", {"saga": saga["saga_id"]})
        policy = active_policy(conn)
        return {"incident": incident, "saga": saga, "steps": steps, "jobs": jobs, "policy": policy}


def read_service(engine, service, saga_id, frozen, commands):
    params = {"saga": saga_id, "sku": frozen["sku"], "order": frozen["order_id"]}
    with readonly(engine) as conn:
        facts = {}
        if service == "order":
            facts["order"] = row(conn, "SELECT order_id,customer_id,amount_minor,state,version FROM orders WHERE saga_id=:saga", params)
            facts["items"] = rows(conn, "SELECT sku,qty,unit_price_minor FROM order_items WHERE order_id=CAST(:order AS uuid) ORDER BY sku", params)
            facts["product"] = row(conn, "SELECT sku,active FROM products WHERE sku=:sku", params)
        elif service == "inventory":
            facts["reservations"] = rows(conn, "SELECT reservation_id,sku,qty,state,version FROM reservations WHERE saga_id=:saga ORDER BY sku", params)
            facts["stock"] = row(conn, "SELECT sku,available,reserved,sold,initial_total,version FROM stock WHERE sku=:sku", params)
        else:
            facts["payment"] = row(conn, "SELECT payment_id,amount_minor,state,version FROM payments WHERE saga_id=:saga", params)
            facts["ledger"] = rows(conn, """
SELECT l.entry_id,l.type,l.amount_minor,l.command_id FROM ledger l
JOIN payments p ON p.payment_id=l.payment_id WHERE p.saga_id=:saga ORDER BY l.type,l.entry_id
""", params)
        receipts = rows(conn, """
SELECT command_id,action,request_hash,result_json FROM command_receipts
WHERE saga_id=:saga ORDER BY command_id
""", params)
        outbox = rows(conn, """
SELECT event_id,command_id,event_type,payload FROM outbox WHERE saga_id=:saga ORDER BY event_id
""", params)
        fence = row(conn, "SELECT token FROM saga_fences WHERE saga_id=:saga", params)
        received = {str(r["command_id"]): r for r in receipts}
        events_by_command = {}
        for event in outbox:
            events_by_command.setdefault(str(event["command_id"]), []).append(event)
        expected_ids = {str(command.id) for name, command in commands if name == service}
        evidence = {}
        for name, command in commands:
            if name != service:
                continue
            receipt = received.get(str(command.id))
            events = events_by_command.get(str(command.id), [])
            result = receipt["result_json"] if receipt else None
            if not receipt and not events:
                evidence[command.action] = {"status": "NOT_FOUND", "command_id": str(command.id)}
            elif (receipt and receipt["request_hash"] == command.request_hash
                  and receipt["action"] == command.action and isinstance(result, dict)
                  and result.get("command_id") == str(command.id)
                  and result.get("saga_id") == str(saga_id) and result.get("service") == service
                  and result.get("action") == command.action
                  and len(events) == 1 and str(events[0]["event_id"]) == result.get("event_id")
                  and events[0]["event_type"] == command.action and events[0]["payload"] == result):
                evidence[command.action] = {"status": "APPLIED", "command_id": str(command.id), "receipt": result}
            else:
                evidence[command.action] = {"status": "CONFLICT", "command_id": str(command.id)}
        unrelated = sorted((set(received) | set(events_by_command)) - expected_ids)
        return {"status": "READY", "facts": facts, "receipts": evidence, "fence": fence,
                "unexpected_command_ids": unrelated}


def read_once(engines, incident_id: UUID) -> dict:
    control = read_control(engines["control"], incident_id)
    saga = control["saga"]
    frozen = saga["request_json"]
    commands = workflow_commands(saga["saga_id"], frozen)
    stores = {}
    for service in ("order", "inventory", "payment"):
        try:
            stores[service] = read_service(engines[service], service, saga["saga_id"], frozen, commands)
        except SQLAlchemyError:
            stores[service] = {"status": "UNAVAILABLE", "facts": {}, "receipts": {
                command.action: {"status": "UNKNOWN", "command_id": str(command.id)}
                for name, command in commands if name == service}}
    return json_copy({"control": control, "stores": stores})


def capture_snapshot(engines, incident_id: UUID) -> dict:
    """Compare two read-only passes. This is a bounded consistency check, not distributed ACID."""
    first = read_once(engines, incident_id)
    second = read_once(engines, incident_id)
    a, b = stable_hash(first), stable_hash(second)
    return {"data": second, "snapshot_hash": b, "snapshot_stable": a == b,
            "first_read_hash": a}


def historical_attempts(control_engine, saga_id: UUID) -> dict:
    """Bounded observed attempt history excluding this saga, not fabricated prediction."""
    with readonly(control_engine) as conn:
        measurements = rows(conn, """
WITH recent AS (
 SELECT s.step_name,a.outcome,a.latency_ms
 FROM step_attempts a JOIN saga_steps s ON s.step_id=a.step_id
 WHERE s.saga_id<>:saga AND a.finished_at IS NOT NULL AND a.latency_ms IS NOT NULL
 ORDER BY a.finished_at DESC LIMIT 1000
)
SELECT step_name,count(*) AS samples,
 count(*) FILTER (WHERE outcome='SUCCEEDED') AS successes,
 avg(latency_ms) FILTER (WHERE outcome='SUCCEEDED') AS avg_success_ms
FROM recent GROUP BY step_name
""", {"saga": saga_id})
    return {r["step_name"]: {"samples": int(r["samples"]), "successes": int(r["successes"]),
                             "avg_success_ms": float(r["avg_success_ms"]) if r["avg_success_ms"] is not None else None}
            for r in measurements}
