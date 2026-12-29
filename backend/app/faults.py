"""Deterministic, bounded demo faults. Never controls real database hosts."""
import hashlib
import json
from uuid import uuid4
from sqlalchemy import text
from app.services.commands import DomainRejected

SCENARIOS = {
    "F1": ("CONFIRM_ORDER", "TIMEOUT_BEFORE", "DB_TIMEOUT_BEFORE_COMMIT"),
    "F2": ("CAPTURE_PAYMENT", "LOST_ACK", "ACK_LOST_AFTER_COMMIT"),
    "F3": ("CAPTURE_PAYMENT", "UNAVAILABLE", "SERVICE_UNAVAILABLE"),
    "F4": ("CONFIRM_ORDER", "UNAVAILABLE", "SERVICE_UNAVAILABLE"),
    "F5": ("RESERVE_STOCK", "DEADLOCK", "SIMULATED_DEADLOCK"),
    "F6": ("CONFIRM_ORDER", "PERMANENT_REJECTION", "CONFIRMATION_POLICY_REJECTED"),
    "F7": ("CAPTURE_PAYMENT", "CRASH_AFTER_COMMIT", "WORKER_CRASH_AFTER_COMMIT"),
    "F8": ("CONFIRM_ORDER", "PERMANENT_REJECTION", "CONFIRMATION_POLICY_REJECTED"),
}


def lock_checkout_key(conn, key: str):
    token = int.from_bytes(hashlib.sha256(("checkout:" + key).encode()).digest()[:8],
                           "big", signed=True)
    conn.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": token})


def arm_fault(control, key: str, scenario: str, count: int, ttl_s: int, actor="demo-admin"):
    if scenario not in SCENARIOS or not 1 <= count <= 3 or not 1 <= ttl_s <= 120:
        raise DomainRejected("INVALID_FAULT")
    if scenario in ("F6", "F7", "F8") and count != 1:
        raise DomainRejected("INVALID_FAULT")
    step, mode, _ = SCENARIOS[scenario]
    with control.begin() as conn:
        lock_checkout_key(conn, key)
        if conn.execute(text("SELECT saga_id FROM sagas WHERE idempotency_key=:key"),
                        {"key": key}).scalar_one_or_none() is not None:
            raise DomainRejected("CHECKOUT_ALREADY_EXISTS")
        fault_id = uuid4()
        result = conn.execute(text(
            "INSERT INTO faults (fault_id,idempotency_key,scenario,step_name,mode,remaining,created_by,expires_at,recovery_crash_pending) "
            "VALUES (:id,:key,:scenario,:step,:mode,:count,:actor,clock_timestamp()+:ttl*interval '1 second',:crash) "
            "ON CONFLICT (idempotency_key) DO NOTHING "
            "RETURNING fault_id,idempotency_key,scenario,step_name,mode,remaining,expires_at"
        ), {"id": fault_id, "key": key, "scenario": scenario, "step": step, "mode": mode,
            "count": count, "actor": actor, "ttl": ttl_s, "crash": scenario == "F8"}).mappings().one_or_none()
        if result is None:
            raise DomainRejected("FAULT_ALREADY_ARMED")
        conn.execute(text(
            "INSERT INTO audit_log (audit_id,actor,action,subject_id,before_after,policy_version) "
            "VALUES (:id,:actor,'ARM_FAULT',:subject,CAST(:details AS jsonb),'v1')"
        ), {"id": uuid4(), "actor": actor, "subject": str(fault_id),
            "details": json.dumps({"scenario": scenario, "step": step, "mode": mode, "count": count})})
        return dict(result)


def bind_fault(conn, key: str, saga_id):
    conn.execute(text(
        "UPDATE faults SET saga_id=:saga WHERE idempotency_key=:key AND saga_id IS NULL "
        "AND remaining>0 AND expires_at>clock_timestamp()"
    ), {"saga": saga_id, "key": key})


def consume_fault(conn, saga_id, step: str):
    """Consume the one-shot fault durably with dispatch intent BEFORE the action."""
    if step == "REFUND_PAYMENT":
        crash = conn.execute(text("UPDATE faults SET recovery_crash_pending=FALSE WHERE saga_id=:saga AND scenario='F8' "
                                  "AND recovery_crash_pending AND expires_at>clock_timestamp() RETURNING fault_id,scenario,remaining"),
                             {"saga": saga_id}).mappings().one_or_none()
        if crash:
            return {**dict(crash), "mode": "CRASH_AFTER_COMMIT"}
    row = conn.execute(text(
        "UPDATE faults SET remaining=remaining-1 WHERE saga_id=:saga AND step_name=:step "
        "AND remaining>0 AND expires_at>clock_timestamp() "
        "RETURNING fault_id,scenario,mode,remaining"
    ), {"saga": saga_id, "step": step}).mappings().one_or_none()
    return dict(row) if row is not None else None


class InjectedFault(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class WorkerInterrupted(Exception):
    """Deliberately exit the worker after a committed effect and before ACK persistence."""


def invoke(service, command, fencing_token: int, fault: dict | None):
    if fault is not None:
        mode = fault["mode"]
        if mode in ("TIMEOUT_BEFORE", "UNAVAILABLE", "DEADLOCK"):
            raise InjectedFault(SCENARIOS[fault["scenario"]][2])
        if mode == "PERMANENT_REJECTION":
            raise DomainRejected(SCENARIOS[fault["scenario"]][2])
    envelope = service.execute(command, fencing_token)
    if fault is not None:
        if fault["mode"] == "LOST_ACK":
            raise InjectedFault("ACK_LOST_AFTER_COMMIT")
        if fault["mode"] == "CRASH_AFTER_COMMIT":
            raise WorkerInterrupted("WORKER_CRASH_AFTER_COMMIT")
    return envelope
