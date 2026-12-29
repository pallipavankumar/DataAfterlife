"""Read actual control facts and persist reproducible risk assessments."""
import json
from uuid import uuid4
from sqlalchemy import text
from app.dependency import analyze_checkout
from app.risk import RiskPolicy, assess
from app.services.commands import DomainRejected


def active_policy(conn, lock: bool = False) -> dict:
    sql = """SELECT a.policy_version,a.activated_at,p.settings
             FROM active_policy a JOIN policies p USING (policy_version) WHERE a.singleton=1"""
    if lock:
        sql += " FOR UPDATE OF a"
    row = conn.execute(text(sql)).mappings().one_or_none()
    if row is None:
        raise DomainRejected("RISK_POLICY_NOT_INITIALIZED")
    result = dict(row)
    # Validate persisted policy before it is used or represented as active.
    RiskPolicy.model_validate(result["settings"])
    return result


def activate_policy(conn, expected_version: str, risk_policy: RiskPolicy, actor: str = "demo-admin") -> dict:
    previous = active_policy(conn, lock=True)
    if previous["policy_version"] != expected_version:
        raise DomainRejected("POLICY_VERSION_CONFLICT")
    version = "risk-" + uuid4().hex
    settings = {**previous["settings"], **risk_policy.model_dump()}
    conn.execute(text(
        "INSERT INTO policies (policy_version,settings) VALUES (:version,CAST(:settings AS jsonb))"
    ), {"version": version, "settings": json.dumps(settings)})
    conn.execute(text(
        "UPDATE active_policy SET policy_version=:version,activated_at=clock_timestamp() WHERE singleton=1"
    ), {"version": version})
    conn.execute(text(
        "UPDATE recovery_plans SET status='STALE' WHERE status IN ('SELECTED','ELIGIBLE') "
        "AND policy_version<>:version"
    ), {"version": version})
    conn.execute(text(
        "INSERT INTO audit_log (audit_id,actor,action,subject_id,before_after,policy_version) "
        "VALUES (:id,:actor,'ACTIVATE_RISK_POLICY',:subject,CAST(:data AS jsonb),:version)"
    ), {"id": uuid4(), "actor": actor, "subject": version, "version": version,
        "data": json.dumps({"before_version": previous["policy_version"],
                            "after_version": version,
                            "before": RiskPolicy.model_validate(previous["settings"]).model_dump(),
                            "after": risk_policy.model_dump()})})
    return active_policy(conn)


def load_facts(conn, saga_id) -> dict:
    row = conn.execute(text(
        "SELECT request_json,created_at,clock_timestamp() AS observed_at "
        "FROM sagas WHERE saga_id=:saga"
    ), {"saga": saga_id}).mappings().one_or_none()
    if row is None:
        raise DomainRejected("SAGA_NOT_FOUND")
    states = dict(conn.execute(text(
        "SELECT step_name,state FROM saga_steps WHERE saga_id=:saga"
    ), {"saga": saga_id}).all())
    return {"frozen": row["request_json"], "created_at": row["created_at"],
            "observed_at": row["observed_at"], "states": states}


def graph_for_saga(conn, saga_id) -> dict:
    facts = load_facts(conn, saga_id)
    failed_step = conn.execute(text(
        "SELECT failed_step FROM incidents WHERE saga_id=:saga AND status<>'RESOLVED' "
        "ORDER BY detected_at DESC LIMIT 1"
    ), {"saga": saga_id}).scalar_one_or_none()
    return analyze_checkout(saga_id, facts["frozen"], facts["states"], failed_step)


def persist_assessment(conn, incident_id, saga_id, failed_step: str, error_type: str) -> dict:
    """Persist the current projection plus an immutable historical snapshot."""
    active = active_policy(conn)
    facts = load_facts(conn, saga_id)
    graph = analyze_checkout(saga_id, facts["frozen"], facts["states"], failed_step)
    result = assess(
        policy=RiskPolicy.model_validate(active["settings"]), policy_version=active["policy_version"],
        frozen=facts["frozen"], started_at=facts["created_at"], assessed_at=facts["observed_at"],
        graph=graph, states=facts["states"], failed_step=failed_step, error_code=error_type,
    )
    assessment_id = uuid4()
    result["assessment_id"] = str(assessment_id)
    params = {"id": incident_id, "assessment": assessment_id, "score": result["risk_score"],
              "tier": result["risk_tier"], "policy": active["policy_version"],
              "factors": json.dumps(result), "graph": json.dumps(graph),
              "when": facts["observed_at"]}
    conn.execute(text(
        "INSERT INTO incident_assessments (assessment_id,incident_id,policy_version,risk_score,risk_tier,"
        "risk_factors,dependency_analysis,assessed_at) "
        "VALUES (:assessment,:id,:policy,:score,:tier,CAST(:factors AS jsonb),CAST(:graph AS jsonb),:when)"
    ), params)
    conn.execute(text(
        "UPDATE incidents SET risk_score=:score,risk_tier=:tier,risk_policy_version=:policy,"
        "risk_factors=CAST(:factors AS jsonb),dependency_analysis=CAST(:graph AS jsonb),assessed_at=:when "
        "WHERE incident_id=:id"
    ), params)
    return result


def backfill_active(conn) -> int:
    """Score only genuinely open older incidents from current recorded facts."""
    rows = conn.execute(text(
        "SELECT incident_id,saga_id,failed_step,error_type FROM incidents "
        "WHERE status<>'RESOLVED' AND risk_score IS NULL ORDER BY detected_at FOR UPDATE"
    )).mappings().all()
    for row in rows:
        persist_assessment(conn, row["incident_id"], row["saga_id"], row["failed_step"], row["error_type"])
    return len(rows)
