"""Execution approval and durable queue binding. No domain write from the API."""
from uuid import UUID, uuid4
import json
from sqlalchemy import text
from app.services.commands import DomainRejected
from app.snapshot import capture_snapshot
from app.planner import compare
from app.reviews import review_gate
from app.coordinator import _event

ACTIVE = ("QUEUED", "RUNNING", "WAITING")


def execution_detail(conn, run_id):
    row = conn.execute(text("SELECT * FROM recovery_runs WHERE run_id=:id"), {"id": run_id}).mappings().one_or_none()
    if not row:
        raise DomainRejected("RECOVERY_RUN_NOT_FOUND")
    result = dict(row)
    result["actions"] = [dict(r) for r in conn.execute(text(
        "SELECT action_id,ordinal,command_id,action_type,target_service,state,attempts,result_json,action_json "
        "FROM recovery_actions WHERE plan_id=:plan ORDER BY ordinal"
    ), {"plan": row["plan_id"]}).mappings()]
    result["attempts"] = [dict(r) for r in conn.execute(text(
        "SELECT a.* FROM recovery_attempts a JOIN recovery_actions r USING(action_id) "
        "WHERE r.plan_id=:plan ORDER BY started_at,attempt_id"
    ), {"plan": row["plan_id"]}).mappings()]
    return result


def get_execution(engines, run_id):
    with engines["control"].connect() as conn:
        return execution_detail(conn, run_id)


def decide(engines, request_id, actor, decision, reason):
    with engines["control"].connect() as conn:
        item = conn.execute(text("""
            SELECT incident_id,plan_id,snapshot_hash FROM recovery_requests WHERE request_id=:id
        """), {"id": request_id}).mappings().one_or_none()
    if item is None:
        raise DomainRejected("REQUEST_NOT_FOUND")
    if decision not in ("approve", "reject"):
        raise DomainRejected("REVIEW_CLOSED")
    return approve(engines, item["incident_id"], item["plan_id"], item["snapshot_hash"],
                   mode=decision, actor=actor, reason=reason, review_id=request_id)


def approve(engines, incident_id, plan_id, expected_snapshot_hash, *,
            mode="direct", actor="demo-admin", reason=None, review_id=None):
    with engines["control"].begin() as conn:
        # Match worker's job -> incident -> policy -> plan lock order.
        job = conn.execute(text("""
SELECT j.* FROM jobs j JOIN incidents i ON i.saga_id=j.saga_id
WHERE i.incident_id=:incident ORDER BY j.created_at DESC LIMIT 1 FOR UPDATE OF j
"""), {"incident": incident_id}).mappings().one_or_none()
        if not job:
            raise DomainRejected("INCIDENT_NOT_FOUND")
        incident = conn.execute(text("SELECT * FROM incidents WHERE incident_id=:id FOR UPDATE"),
                                {"id": incident_id}).mappings().one()
        previous = conn.execute(text("SELECT run_id,snapshot_hash FROM recovery_runs WHERE plan_id=:p AND incident_id=:i"),
                                {"p": plan_id, "i": incident_id}).mappings().one_or_none()
        if previous:
            if mode != "direct":
                raise DomainRejected("REVIEW_CLOSED")
            if previous["snapshot_hash"] != expected_snapshot_hash:
                raise DomainRejected("STALE_PLAN")
            return execution_detail(conn, previous["run_id"])
        if incident["status"] == "RESOLVED" or job["status"] in ("RUNNING", "DONE"):
            raise DomainRejected("RECOVERY_CONFLICT")
        if conn.execute(text("SELECT 1 FROM recovery_runs WHERE saga_id=:saga AND "
                             "(state IN ('QUEUED','RUNNING','WAITING') OR (state='MANUAL_REQUIRED' AND started_at IS NOT NULL "
                             "AND EXISTS (SELECT 1 FROM recovery_actions a WHERE a.plan_id=recovery_runs.plan_id AND a.attempts>0 "
                             "AND a.action_json->>'mode'='DOMAIN_WRITE')))"),
                        {"saga": job["saga_id"]}).first():
            raise DomainRejected("RECOVERY_CONFLICT")
        active = conn.execute(text("SELECT policy_version FROM active_policy WHERE singleton=1 FOR SHARE")).scalar_one()
        plan = conn.execute(text("""
SELECT p.*,s.snapshot_json,s.snapshot_stable
FROM recovery_plans p JOIN recovery_simulations s USING(simulation_id)
WHERE p.plan_id=:plan AND p.incident_id=:incident FOR UPDATE OF p
"""), {"plan": plan_id, "incident": incident_id}).mappings().one_or_none()
        if not plan:
            raise DomainRejected("PLAN_NOT_FOUND")
        if plan["status"] == "REJECTED":
            raise DomainRejected("UNSAFE_PLAN")
        if (plan["status"] not in ("SELECTED", "ELIGIBLE") or not plan["snapshot_stable"]
                or plan["policy_version"] != active or plan["snapshot_hash"] != expected_snapshot_hash):
            raise DomainRejected("STALE_PLAN")
        snapshot = capture_snapshot(engines, incident_id)
        if not snapshot["snapshot_stable"] or snapshot["snapshot_hash"] != expected_snapshot_hash:
            raise DomainRejected("STALE_PLAN")
        # The scorer is advisory. Reconstruct actual eligibility/actions server-side.
        candidate = next((c for c in compare(snapshot)["candidates"] if c["plan_type"] == plan["plan_type"]), None)
        if not candidate or candidate["status"] != "ELIGIBLE" or candidate["actions"] != plan["action_list"]:
            raise DomainRejected("UNSAFE_PLAN")
        amount = snapshot["data"]["control"]["saga"]["request_json"].get("amount_minor")
        review = review_gate(conn, plan, amount, actor, mode, reason, review_id)
        if review is not None:
            return review
        run = uuid4()
        conn.execute(text("""
INSERT INTO recovery_runs(run_id,plan_id,saga_id,incident_id,job_id,state,approved_by,policy_version,snapshot_hash)
VALUES (:r,:p,:s,:i,:j,'QUEUED',:actor,:v,:h)
"""), {"actor": actor, "r": run, "p": plan_id, "s": job["saga_id"], "i": incident_id, "j": job["job_id"], "v": active, "h": expected_snapshot_hash})
        if review_id:
            conn.execute(text("UPDATE recovery_requests SET run_id=:run WHERE request_id=:id"),
                         {"run": run, "id": review_id})
        conn.execute(text("UPDATE recovery_plans SET status='STALE' WHERE incident_id=:i AND status IN ('SELECTED','ELIGIBLE')"),
                     {"i": incident_id})
        conn.execute(text("UPDATE recovery_plans SET status='SELECTED' WHERE plan_id=:p"), {"p": plan_id})
        conn.execute(text("UPDATE jobs SET status='PENDING',recovery_run_id=:r,due_at=clock_timestamp(),lease_owner=NULL,lease_until=NULL WHERE job_id=:j"),
                     {"r": run, "j": job["job_id"]})
        conn.execute(text("UPDATE sagas SET state='RECOVERING',version=version+1,updated_at=clock_timestamp() WHERE saga_id=:s"),
                     {"s": job["saga_id"]})
        conn.execute(text("INSERT INTO audit_log(audit_id,actor,action,subject_id,before_after,policy_version,timestamp) "
                          "VALUES (:id,:actor,'APPROVE_RECOVERY',:subject,CAST(:details AS jsonb),:policy,clock_timestamp())"),
                     {"id": uuid4(), "actor": actor, "subject": str(run), "details": json.dumps({"plan_id": str(plan_id), "snapshot_hash": expected_snapshot_hash,
                                                                                  "plan_type": plan["plan_type"]}), "policy": active})
        _event(conn, job["saga_id"], "control", "RECOVERY_QUEUED", "SUCCEEDED", {"run_id": str(run), "plan_id": str(plan_id)})
        if review_id:
            return {"request_id": review_id, "status": "QUEUED", "run_id": run}
        return execution_detail(conn, run)
