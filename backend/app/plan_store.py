"""Advisory plan persistence; no business-store writes or execution endpoint."""
import json
from uuid import UUID, uuid4
from sqlalchemy import text
from app.snapshot import capture_snapshot, historical_attempts, read_control, json_copy
from app.services.commands import DomainRejected, stable_hash
from app.planner import compare
from app.reviews import audit, invalidate


def _load(conn, incident_id, simulation_id=None):
    if simulation_id is None:
        sql = "SELECT * FROM recovery_simulations WHERE incident_id=:incident ORDER BY created_at DESC,simulation_id DESC LIMIT 1"
        params = {"incident": incident_id}
    else:
        sql = "SELECT * FROM recovery_simulations WHERE incident_id=:incident AND simulation_id=:simulation"
        params = {"incident": incident_id, "simulation": simulation_id}
    row = conn.execute(text(sql), params).mappings().one_or_none()
    if row is None:
        raise DomainRejected("SIMULATION_NOT_FOUND")
    plans = conn.execute(text(
        "SELECT p.plan_id,p.plan_type,p.action_list,p.snapshot_hash,p.score,p.status,p.reason,p.policy_version,"
        "p.simulation_result,p.components,p.created_at,r.run_id AS execution_run_id,r.state AS execution_state FROM recovery_plans p "
        "LEFT JOIN recovery_runs r ON r.plan_id=p.plan_id WHERE p.simulation_id=:simulation ORDER BY CASE WHEN p.status='SELECTED' THEN 0 WHEN p.status='ELIGIBLE' THEN 1 ELSE 2 END,"
        "p.score NULLS LAST,p.plan_type"
    ), {"simulation": row["simulation_id"]}).mappings().all()
    result = dict(row)
    result["candidates"] = [dict(plan) for plan in plans]
    return result


def _public(result, fresh: bool):
    result = dict(result)
    result["fresh"] = fresh
    result["advisory_only"] = True
    result["snapshot"] = result.pop("snapshot_json")
    candidates = []
    for row in result["candidates"]:
        plan = dict(row)
        plan["persisted_status"] = plan["status"]
        if not fresh and plan["status"] in ("SELECTED", "ELIGIBLE") and plan.get("execution_state") not in ("QUEUED", "RUNNING", "WAITING"):
            plan["status"] = "STALE"
        candidates.append(plan)
    result["candidates"] = candidates
    # A historical recommended id is not an executable or currently fresh plan.
    result["recommendation_note"] = ("Advisory projection only; no service mutations were executed by simulation."
                                     if fresh else
                                     "Snapshot changed, was unstable, or the incident closed. Re-simulate before any future execution.")
    return result


def simulate(engines, incident_id: UUID, *, history_override=None, actor="system"):
    snapshot = capture_snapshot(engines, incident_id)
    control = snapshot["data"]["control"]
    if control["incident"]["status"] == "RESOLVED":
        raise DomainRejected("INCIDENT_ALREADY_RESOLVED")
    history = historical_attempts(engines["control"], UUID(control["saga"]["saga_id"])) if history_override is None else history_override
    comparison = compare(snapshot, history)
    simulation_id = uuid4()
    plan_ids = {c["plan_type"]: uuid4() for c in comparison["candidates"]}
    policy_version = control["policy"]["policy_version"]
    with engines["control"].begin() as conn:
        incident = conn.execute(text(
            "SELECT incident_id,status FROM incidents WHERE incident_id=:incident FOR UPDATE"
        ), {"incident": incident_id}).mappings().one_or_none()
        if incident is None:
            raise DomainRejected("INCIDENT_NOT_FOUND")
        if incident["status"] == "RESOLVED":
            raise DomainRejected("INCIDENT_ALREADY_RESOLVED")
        if conn.execute(text("SELECT 1 FROM recovery_runs WHERE incident_id=:i AND state IN ('QUEUED','RUNNING','WAITING')"), {"i": incident_id}).first():
            raise DomainRejected("RECOVERY_CONFLICT")
        # Re-read the control evidence as a separate read-only snapshot. Control
        # rows are not mutated by this comparison. The incident lock serializes
        # competing simulation persistence and worker incident updates.
        current = json_copy(read_control(engines["control"], incident_id))
        control_matches = stable_hash(current) == stable_hash(control)
        recommended = plan_ids[comparison["selected_plan_type"]] if control_matches else None
        reason = comparison["recommendation_reason"] if control_matches else "Control evidence changed during simulation; re-simulate."
        conn.execute(text(
            "UPDATE recovery_plans SET status='STALE' WHERE incident_id=:incident AND status IN ('SELECTED','ELIGIBLE')"
        ), {"incident": incident_id})
        conn.execute(text(
            "INSERT INTO recovery_simulations (simulation_id,incident_id,snapshot_hash,snapshot_json,"
            "snapshot_stable,policy_version,recommended_plan_id,recommendation_reason) "
            "VALUES (:id,:incident,:hash,CAST(:data AS jsonb),:stable,:policy,:selected,:reason)"
        ), {"id": simulation_id, "incident": incident_id, "hash": snapshot["snapshot_hash"],
            "data": json.dumps({**snapshot, "gate_issues": comparison["gate_issues"]}),
            "stable": snapshot["snapshot_stable"] and control_matches, "policy": policy_version,
            "selected": recommended, "reason": reason})
        for candidate in comparison["candidates"]:
            plan_id = plan_ids[candidate["plan_type"]]
            status = candidate["status"]
            if status == "ELIGIBLE":
                status = "STALE" if not control_matches else "SELECTED" if plan_id == recommended else "ELIGIBLE"
            conn.execute(text(
                "INSERT INTO recovery_plans (plan_id,incident_id,plan_type,action_list,snapshot_hash,score,status,"
                "reason,policy_version,simulation_id,simulation_result,components) "
                "VALUES (:id,:incident,:type,CAST(:actions AS jsonb),:hash,:score,:status,CAST(:reason AS jsonb),"
                ":policy,:simulation,CAST(:result AS jsonb),CAST(:components AS jsonb))"
            ), {"id": plan_id, "incident": incident_id, "type": candidate["plan_type"],
                "actions": json.dumps(candidate["actions"]), "hash": snapshot["snapshot_hash"],
                "score": candidate["score"], "status": status,
                "reason": json.dumps({"reasons": candidate["reasons"], "advisory_only": True}),
                "policy": policy_version, "simulation": simulation_id,
                "result": json.dumps(candidate["simulation"]), "components": json.dumps(candidate["components"])})
        invalidate(conn, incident_id, actor, policy_version, "New simulation")
        audit(conn, actor, "SIMULATE_RECOVERY", incident_id, policy_version,
              simulation_id=simulation_id, snapshot_hash=snapshot["snapshot_hash"])
        result = _load(conn, incident_id, simulation_id)
    # Recheck actual live versions after persisting control evidence. No claim
    # that the read-only snapshot is globally atomic or a future execution lock.
    latest = capture_snapshot(engines, incident_id)
    fresh = (result["snapshot_stable"] and latest["snapshot_stable"]
             and latest["snapshot_hash"] == result["snapshot_hash"]
             and latest["data"]["control"]["incident"]["status"] != "RESOLVED")
    return _public(result, fresh)


def get_simulation(engines, incident_id: UUID, simulation_id: UUID | None = None):
    with engines["control"].connect() as conn:
        result = _load(conn, incident_id, simulation_id)
    current = capture_snapshot(engines, incident_id)
    fresh = (result["snapshot_stable"] and current["snapshot_stable"]
             and current["snapshot_hash"] == result["snapshot_hash"]
             and current["data"]["control"]["incident"]["status"] != "RESOLVED"
             and any(plan["status"] == "SELECTED" for plan in result["candidates"]))
    return _public(result, fresh)
