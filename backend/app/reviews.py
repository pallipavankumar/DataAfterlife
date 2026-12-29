"""Review records share the recovery transaction, including the final enqueue."""
from datetime import datetime, timezone
import json
from uuid import uuid4

from sqlalchemy import text

from app.services.commands import DomainRejected
from app.snapshot import readonly, row, rows

# Fixed independently of the editable scoring weights.
DUAL_THRESHOLD = 1_500_000


def required_votes(amount):
    if type(amount) is not int or amount < 0:
        raise DomainRejected("UNSAFE_PLAN")
    return 2 if amount >= DUAL_THRESHOLD else 1


def audit(conn, actor, action, incident_id, policy, **data):
    conn.execute(text("""
INSERT INTO audit_log(audit_id,actor,action,subject_id,before_after,policy_version,timestamp)
VALUES (:id,:actor,:action,:subject,CAST(:data AS jsonb),:policy,clock_timestamp())
"""), dict(id=uuid4(), actor=actor, action=action, subject=str(incident_id),
           data=json.dumps(data, default=str), policy=policy))


def invalidate(conn, incident_id, actor, policy, reason):
    pending = conn.execute(text("""
UPDATE recovery_requests SET status='STALE' WHERE incident_id=:id AND status='PENDING'
RETURNING request_id
"""), {"id": incident_id}).scalar_one_or_none()
    if pending:
        audit(conn, actor, "STALE_REQUEST", incident_id, policy, request_id=pending, reason=reason)


def next_status(item, actor, decision):
    if item["status"] != "PENDING" or decision not in ("approve", "reject"):
        raise DomainRejected("REVIEW_CLOSED")
    if actor == item["requested_by"] or any(d["actor"] == actor for d in item["decisions"]):
        raise DomainRejected("DISTINCT_REVIEWER_REQUIRED")
    if decision == "reject":
        return "REJECTED"
    return "QUEUED" if len(item["decisions"]) + 1 == item["required_votes"] else "PENDING"


def review_gate(conn, plan, amount, actor, mode, reason, review_id):
    """Called under the job, incident and plan locks. None permits queueing."""
    iid, pid, policy = plan["incident_id"], plan["plan_id"], plan["policy_version"]
    needed = required_votes(amount)
    if mode == "direct":
        if needed > 1 or conn.execute(text(
                "SELECT 1 FROM recovery_requests WHERE incident_id=:i LIMIT 1"), {"i": iid}).first():
            raise DomainRejected("REVIEW_REQUIRED")
        return
    if mode == "request":
        if conn.execute(text("""SELECT 1 FROM recovery_requests WHERE incident_id=:i
                              AND (plan_id=:p OR status='PENDING')"""), {"i": iid, "p": pid}).first():
            raise DomainRejected("REQUEST_EXISTS")
        rid = uuid4()
        conn.execute(text("""
INSERT INTO recovery_requests(request_id,incident_id,plan_id,snapshot_hash,amount_minor,
                              required_votes,requested_by,reason,status)
VALUES (:id,:i,:p,:h,:a,:n,:actor,:reason,'PENDING')
"""), dict(id=rid, i=iid, p=pid, h=plan["snapshot_hash"], a=amount, n=needed, actor=actor, reason=reason))
        audit(conn, actor, "REQUEST_RECOVERY", iid, policy, request_id=rid, plan_id=pid,
              reason=reason, required_votes=needed, snapshot_hash=plan["snapshot_hash"], amount_minor=amount)
        return {"request_id": rid, "status": "PENDING", "required_votes": needed}
    item = row(conn, """SELECT * FROM recovery_requests WHERE request_id=:id
                       AND incident_id=:i AND plan_id=:p FOR UPDATE""", dict(id=review_id, i=iid, p=pid))
    if (not item or item["snapshot_hash"] != plan["snapshot_hash"]
            or item["amount_minor"] != amount or item["required_votes"] != needed):
        raise DomainRejected("STALE_PLAN")
    status = next_status(item, actor, mode)
    vote = dict(actor=actor, decision=mode, reason=reason, at=datetime.now(timezone.utc).isoformat())
    conn.execute(text("""UPDATE recovery_requests SET decisions=decisions || CAST(:vote AS jsonb),
                         status=:status WHERE request_id=:id"""),
                 dict(vote=json.dumps([vote]), status=status, id=review_id))
    audit(conn, actor, "REVIEW_RECOVERY", iid, policy, request_id=review_id,
          decision=mode, reason=reason, status=status, plan_id=pid)
    if status != "QUEUED":
        return {"request_id": review_id, "status": status, "required_votes": needed}


LIST = """
SELECT q.*,p.plan_type,p.action_list,p.policy_version,i.saga_id,i.failed_step,i.risk_tier,
       i.risk_score,r.state AS execution_state,s.deadline,
       GREATEST(0,CEIL(EXTRACT(EPOCH FROM (s.deadline-now()))))::int AS seconds_left,
       CASE WHEN q.status='PENDING' AND (p.status NOT IN ('SELECTED','ELIGIBLE')
            OR i.status='RESOLVED' OR p.policy_version<>a.policy_version
            OR (s.deadline<=now()) IS DISTINCT FROM
               CAST(sim.snapshot_json #>> '{data,control,saga,deadline_expired}' AS boolean))
            THEN 'STALE' ELSE q.status END AS display_status
FROM recovery_requests q JOIN recovery_plans p ON p.plan_id=q.plan_id
JOIN recovery_simulations sim ON sim.simulation_id=p.simulation_id
JOIN incidents i ON i.incident_id=q.incident_id JOIN sagas s ON s.saga_id=i.saga_id
JOIN active_policy a ON a.singleton=1 LEFT JOIN recovery_runs r ON r.run_id=q.run_id
"""


def list_reviews(engine, offset, limit):
    with readonly(engine) as conn:
        items = rows(conn, "SELECT * FROM (" + LIST + """) AS inbox
                           ORDER BY (display_status='PENDING') DESC,created_at DESC,request_id
                           LIMIT :limit OFFSET :offset""", dict(limit=limit, offset=offset))
        return dict(items=items, total=conn.execute(text("SELECT count(*) FROM recovery_requests")).scalar_one(),
                    dual_threshold_minor=DUAL_THRESHOLD)


def incident_report(engine, iid):
    from app.recovery import execution_detail
    with readonly(engine) as conn:
        params = {"id": iid}
        incident = row(conn, "SELECT * FROM incidents WHERE incident_id=:id", params)
        if not incident:
            raise DomainRejected("INCIDENT_NOT_FOUND")
        params["s"] = incident["saga_id"]
        runs = rows(conn, "SELECT run_id FROM recovery_runs WHERE incident_id=:id ORDER BY created_at", params)
        return dict(
            generated_at=conn.execute(text("SELECT now()")).scalar_one(), incident=incident,
            checkout=row(conn, """SELECT saga_id,order_id,state,deadline,request_json->>'sku' AS sku,
                         CAST(request_json->>'amount_minor' AS bigint) AS amount_minor
                         FROM sagas WHERE saga_id=:s""", params),
            assessments=rows(conn, "SELECT * FROM incident_assessments WHERE incident_id=:id ORDER BY assessed_at", params),
            timeline=rows(conn, """SELECT observed_at,service,operation,outcome,error_code,latency_ms
                                FROM events WHERE saga_id=:s ORDER BY observed_at,event_id""", params),
            plans=rows(conn, """SELECT plan_id,simulation_id,plan_type,score,reason,status,policy_version,snapshot_hash
                             FROM recovery_plans WHERE incident_id=:id ORDER BY created_at,plan_type""", params),
            reviews=rows(conn, LIST + " WHERE q.incident_id=:id ORDER BY q.created_at", params),
            runs=[execution_detail(conn, r["run_id"]) for r in runs],
            audit=rows(conn, """SELECT * FROM audit_log WHERE subject_id=CAST(:id AS text)
                    OR subject_id IN (SELECT CAST(run_id AS text) FROM recovery_runs WHERE incident_id=:id)
                    OR subject_id IN (SELECT CAST(fault_id AS text) FROM faults WHERE saga_id=:s)
                    ORDER BY timestamp,audit_id""", params))
