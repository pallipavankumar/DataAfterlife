"""Collect measured local health and completed attempts; persist advisory output.

No call to coordinator, service commands, recovery or risk scoring is made.
"""
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
from app.health import probe
from app.prediction.features import SERVICES,aggregate,WINDOW_S,STRIDE_S,HORIZON_S
from app.prediction.infer import load_model,predict,MODEL_DIR
from app.services.commands import DomainRejected
import json


def _bucket(now):
    return datetime.fromtimestamp(int(now.timestamp())//STRIDE_S*STRIDE_S,timezone.utc)


def _attempts(conn,now):
    # Forward attempts and compensation attempts live in separate journals.
    # Approved forward operations may be recorded in both; dedupe by attempt_id.
    sql="""
SELECT CASE WHEN s.step_name IN ('CREATE_ORDER','CONFIRM_ORDER') THEN 'order'
            WHEN s.step_name IN ('RESERVE_STOCK','COMMIT_STOCK') THEN 'inventory'
            ELSE 'payment' END AS service,
       a.finished_at AS observed_at,a.outcome,a.latency_ms,a.evidence->>'error_code' AS error_code,
       (SELECT count(*) FROM step_attempts p WHERE p.step_id=a.step_id AND
          (p.started_at,p.attempt_id)<=(a.started_at,a.attempt_id)) AS attempt_no
FROM step_attempts a JOIN saga_steps s USING(step_id)
WHERE a.finished_at>:start AND a.finished_at<=:now AND a.outcome IS NOT NULL
UNION ALL
SELECT r.target_service, a.finished_at,a.outcome,a.latency_ms,a.evidence->>'error_code',
       (SELECT count(*) FROM recovery_attempts p WHERE p.action_id=a.action_id AND
          (p.started_at,p.attempt_id)<=(a.started_at,a.attempt_id))
FROM recovery_attempts a JOIN recovery_actions r USING(action_id)
WHERE a.finished_at>:start AND a.finished_at<=:now AND a.outcome IS NOT NULL
AND r.target_service IN ('order','inventory','payment') AND r.action_json->>'mode'='DOMAIN_WRITE'
AND NOT EXISTS (SELECT 1 FROM step_attempts p WHERE p.attempt_id=a.attempt_id)
"""
    return [dict(r) for r in conn.execute(text(sql),{"start":now-timedelta(seconds=WINDOW_S),"now":now}).mappings()]


def _list(conn,service=None,limit=60,latest=False):
    # Latest per service or chronological history; stale history is labelled,
    # never displayed as a new live forecast.
    base="SELECT *,EXTRACT(EPOCH FROM (clock_timestamp()-window_end)) AS age_s FROM predictions WHERE (CAST(:service AS text) IS NULL OR service=:service)"
    if latest:
        sql="SELECT * FROM (SELECT DISTINCT ON (service) q.* FROM ("+base+") q ORDER BY service,window_end DESC,prediction_id DESC) AS latest_rows ORDER BY window_end DESC,service LIMIT :limit"
    else:
        sql=base+" ORDER BY window_end DESC,service,prediction_id DESC LIMIT :limit"
    rows=[]
    for row in conn.execute(text(sql),{"service":service,"limit":limit}).mappings():
        result=dict(row)
        result["age_s"]=max(0,float(row["age_s"]))
        result["is_stale"]=result["age_s"]>HORIZON_S
        result["current_probability"]=None if result["is_stale"] else result["probability"]
        result["current_warning"]=None if result["is_stale"] else result["warning"]
        result["observed_reason"]=row["data_quality"].get("observed_reason")
        rows.append(result)
    return rows


def list_predictions(engines,service=None,limit=60,latest=False):
    with engines["control"].connect() as conn:
        return _list(conn,service,limit,latest)


def collect(settings,engines,model_dir=MODEL_DIR):
    package,manifest,reason=load_model(model_dir)
    # Measurements only, in parallel. No injected health status or fake values.
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures={name:executor.submit(probe,settings.stores[name],engines[name]) for name in SERVICES}
        probes={name:f.result() for name,f in futures.items()}
    with engines["control"].begin() as conn:
        if not conn.execute(text("SELECT pg_try_advisory_xact_lock(401996042)")).scalar_one():
            raise DomainRejected("MONITOR_BUSY")
        now=conn.execute(text("SELECT clock_timestamp()")).scalar_one()
        bucket=_bucket(now)
        if conn.execute(text("SELECT count(*) FROM predictions WHERE sample_bucket=:b"),{"b":bucket}).scalar_one()==3:
            return _list(conn,limit=3,latest=True)
        queue=conn.execute(text("SELECT count(*) FROM jobs WHERE status IN ('PENDING','RUNNING')")).scalar_one()
        active=conn.execute(text("SELECT count(*) FROM sagas WHERE state NOT IN ('COMPLETED','COMPENSATED','MANUAL_REQUIRED')")).scalar_one()
        horizon=conn.execute(text("SELECT (p.settings->>'prediction_horizon_s')::int FROM active_policy a JOIN policies p USING(policy_version) WHERE a.singleton=1")).scalar_one_or_none() or HORIZON_S
        for name,item in probes.items():
            conn.execute(text("""
INSERT INTO telemetry_probes(probe_id,service,sample_bucket,observed_at,ready,status,latency_ms,queue_depth,active_saga_count)
VALUES (:id,:service,:bucket,:now,:ready,:status,:latency,:queue,:active) ON CONFLICT(service,sample_bucket) DO NOTHING
"""),{"id":uuid4(),"service":name,"bucket":bucket,"now":now,"ready":item["status"]=="ready","status":item["status"],
       "latency":item["latency_ms"],"queue":queue,"active":active})
        attempts=_attempts(conn,now)
        samples=[dict(r) for r in conn.execute(text(
            "SELECT service,observed_at,ready,queue_depth,active_saga_count FROM telemetry_probes WHERE observed_at>:start AND observed_at<=:now"
        ),{"start":now-timedelta(seconds=WINDOW_S),"now":now}).mappings()]
        for name in SERVICES:
            events=[r for r in attempts if r["service"]==name]
            measures=[r for r in samples if r["service"]==name]
            f,q=aggregate(name,now,events,measures)
            result=predict(f,q,probes[name]["status"]=="ready",package,reason,horizon)
            quality={**q,"observed_reason":result["observed_reason"],"source":"MEASURED_LOCAL","model_training_source":"SYNTHETIC_ONLY" if result["mode"]=="MODEL" else None}
            conn.execute(text("""
INSERT INTO predictions(prediction_id,service,window_end,sample_bucket,horizon_s,probability,
 model_version,feature_json,threshold,mode,warning,observed_warning,reason,data_quality)
VALUES (:id,:service,:now,:bucket,:horizon,:probability,:model,CAST(:f AS jsonb),:threshold,:mode,:warning,:observed,:reason,CAST(:q AS jsonb))
ON CONFLICT(service,sample_bucket) DO NOTHING
"""),{"id":uuid4(),"service":name,"now":now,"bucket":bucket,"horizon":result["horizon_s"],
       "probability":result["probability"],"model":result["model_version"],"f":json.dumps(f),
       "threshold":result["threshold"],"mode":result["mode"],"warning":result["warning"],"observed":result["observed_warning"],
       "reason":result["reason"],"q":json.dumps(quality)})
        return _list(conn,limit=3,latest=True)
