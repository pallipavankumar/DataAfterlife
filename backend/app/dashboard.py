"""Read-only operational aggregates and paginated dashboard projections."""
from datetime import timedelta
from sqlalchemy import text


def overview(conn,hours):
    now=conn.execute(text("SELECT clock_timestamp()")).scalar_one()
    start=now-timedelta(hours=hours)
    params={"start":start,"now":now}
    states={r.state:int(r.count) for r in conn.execute(text(
        "SELECT state,count(*) AS count FROM sagas WHERE created_at>=:start AND created_at<=:now GROUP BY state"
    ),params)}
    active=conn.execute(text("SELECT count(*) FROM incidents WHERE status<>'RESOLVED'")).scalar_one()
    counts=conn.execute(text("""
SELECT count(*) AS resolved,
       percentile_cont(.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (resolved_at-detected_at))*1000) AS median_ms,
       percentile_cont(.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (resolved_at-detected_at))*1000) AS p95_ms
FROM incidents WHERE status='RESOLVED' AND resolved_at>=:start AND resolved_at<=:now
"""),params).mappings().one()
    recent=conn.execute(text("""
SELECT incident_id,saga_id,status,risk_score,risk_tier,failed_step,error_type,detected_at,resolved_at
FROM incidents ORDER BY detected_at DESC,incident_id LIMIT 8
""")).mappings().all()
    # Same completed-attempt journals as the monitor, deduplicating forward
    # operations also represented in recovery_attempts.
    services=conn.execute(text("""
WITH attempts AS (
 SELECT CASE WHEN s.step_name IN ('CREATE_ORDER','CONFIRM_ORDER') THEN 'order'
             WHEN s.step_name IN ('RESERVE_STOCK','COMMIT_STOCK') THEN 'inventory' ELSE 'payment' END AS service,
        a.outcome,a.latency_ms
 FROM step_attempts a JOIN saga_steps s USING(step_id)
 WHERE a.finished_at>=:start AND a.finished_at<=:now AND a.outcome IS NOT NULL
 UNION ALL
 SELECT r.target_service,a.outcome,a.latency_ms
 FROM recovery_attempts a JOIN recovery_actions r USING(action_id)
 WHERE a.finished_at>=:start AND a.finished_at<=:now AND a.outcome IS NOT NULL
 AND r.target_service IN ('order','inventory','payment') AND r.action_json->>'mode'='DOMAIN_WRITE'
 AND NOT EXISTS (SELECT 1 FROM step_attempts p WHERE p.attempt_id=a.attempt_id)
)
SELECT service,count(*) AS attempts,count(*) FILTER (WHERE outcome<>'SUCCEEDED') AS errors,
       percentile_cont(.5) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
       percentile_cont(.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
FROM attempts GROUP BY service ORDER BY service
"""),params).mappings().all()
    # The granularity is server-defined (hour or day), not interpolated input.
    unit="hour" if hours<=48 else "day"
    trend=conn.execute(text(f"""
WITH buckets AS (
 SELECT generate_series(date_trunc('{unit}',CAST(:start AS timestamptz)),
                        date_trunc('{unit}',CAST(:now AS timestamptz)),interval '1 {unit}') AS bucket
), activity AS (
 SELECT date_trunc('{unit}',created_at) AS bucket,count(*) AS total,
 count(*) FILTER(WHERE state='COMPLETED') AS completed,
 count(*) FILTER(WHERE state='COMPENSATED') AS compensated
 FROM sagas WHERE created_at>=:start AND created_at<=:now GROUP BY 1
)
SELECT b.bucket,COALESCE(a.total,0) AS total,COALESCE(a.completed,0) AS completed,
       COALESCE(a.compensated,0) AS compensated
FROM buckets b LEFT JOIN activity a USING(bucket) ORDER BY b.bucket
"""),params).mappings().all()
    total=sum(states.values())
    verified=states.get("COMPLETED",0)+states.get("COMPENSATED",0)
    return {"as_of":now,"from":start,"hours":hours,"total_sagas":total,"states":states,
            "verified_sagas":verified,"verified_fraction":verified/total if total else None,
            "active_incidents":active,"resolved_incidents":counts["resolved"],
            "median_recovery_ms":counts["median_ms"],"p95_recovery_ms":counts["p95_ms"],
            "services":[dict(r) for r in services],"trend":[dict(r) for r in trend],
            "recent_incidents":[dict(r) for r in recent],"trend_granularity":unit}


SAGA_FILTER="""
(CAST(:state AS text) IS NULL OR s.state=:state)
AND (:search='' OR strpos(lower(CAST(s.saga_id AS text)),lower(:search))>0
 OR strpos(lower(CAST(s.order_id AS text)),lower(:search))>0
 OR strpos(lower(s.request_json->>'sku'),lower(:search))>0)
"""


def sagas(conn,state,search,limit,offset):
    params={"state":state,"search":search,"limit":limit,"offset":offset}
    total=conn.execute(text("SELECT count(*) FROM sagas s WHERE "+SAGA_FILTER),params).scalar_one()
    rows=conn.execute(text("""
SELECT s.saga_id,s.order_id,s.state,s.created_at,s.updated_at,s.deadline,
 s.request_json->>'sku' AS sku,(s.request_json->>'quantity')::int AS quantity,
 (s.request_json->>'amount_minor')::bigint AS amount_minor,i.incident_id
FROM sagas s LEFT JOIN LATERAL (
 SELECT incident_id FROM incidents WHERE saga_id=s.saga_id ORDER BY detected_at DESC LIMIT 1
) i ON TRUE WHERE """+SAGA_FILTER+" ORDER BY s.created_at DESC,s.saga_id LIMIT :limit OFFSET :offset"),params).mappings().all()
    return {"items":[dict(r) for r in rows],"total":total,"limit":limit,"offset":offset}


def audit_history(conn,limit,offset):
    rows=conn.execute(text("""
SELECT audit_id,actor,action,subject_id,before_after,policy_version,result,timestamp
FROM audit_log ORDER BY timestamp DESC,audit_id DESC LIMIT :limit OFFSET :offset
"""),{"limit":limit,"offset":offset}).mappings().all()
    total=conn.execute(text("SELECT count(*) FROM audit_log")).scalar_one()
    return {"items":[dict(r) for r in rows],"total":total,"limit":limit,"offset":offset}
