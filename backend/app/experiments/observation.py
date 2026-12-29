"""Scoped advisory observation for a benchmark batch. No synthetic scores."""
from datetime import datetime, timezone
from time import monotonic, perf_counter
from sqlalchemy import text
from app.health import probe
from app.prediction.features import aggregate, SERVICES, WINDOW_S
from app.prediction.infer import predict

ATTEMPTS_SQL = """
WITH all_attempts AS (
 SELECT CASE WHEN s.step_name IN ('CREATE_ORDER','CONFIRM_ORDER') THEN 'order'
             WHEN s.step_name IN ('RESERVE_STOCK','COMMIT_STOCK') THEN 'inventory' ELSE 'payment' END AS service,
 a.finished_at AS observed_at,a.outcome,a.latency_ms,a.evidence->>'error_code' AS error_code,
 row_number() OVER(PARTITION BY a.step_id ORDER BY a.started_at,a.attempt_id) AS attempt_no
 FROM step_attempts a JOIN saga_steps s USING (step_id) WHERE s.saga_id=ANY(CAST(:scope AS uuid[]))
 UNION ALL
 SELECT r.target_service,a.finished_at,a.outcome,a.latency_ms,a.evidence->>'error_code',
 row_number() OVER(PARTITION BY a.action_id ORDER BY a.started_at,a.attempt_id)
 FROM recovery_attempts a JOIN recovery_actions r USING(action_id)
 JOIN recovery_runs run ON run.plan_id=r.plan_id
 WHERE run.saga_id=ANY(CAST(:scope AS uuid[])) AND r.action_json->>'mode'='DOMAIN_WRITE'
 AND NOT EXISTS(SELECT 1 FROM step_attempts sa WHERE sa.attempt_id=a.attempt_id)
) SELECT * FROM all_attempts WHERE observed_at IS NOT NULL AND outcome IS NOT NULL
"""


def scope_value(ids):
    return "{" + ",".join(str(x) for x in ids) + "}"


class Observer:
    def __init__(self, settings, engines, package, reason, enabled):
        self.settings, self.engines = settings, engines
        self.package, self.reason, self.enabled = package, reason, enabled
        self.samples, self.outputs = [], []
        self.last = -1e10
        self.warning = False
        self.elapsed_ms = 0

    def observe(self, ids, force=False):
        if not self.enabled or (not force and monotonic()-self.last<10):
            return
        self.last = monotonic()
        start=perf_counter()
        p={"scope":scope_value(ids)}
        # Query actual local facts before forming a score; never use scenario/future labels.
        with self.engines["control"].connect() as conn:
            now=conn.execute(text("SELECT clock_timestamp()")).scalar_one()
            attempts=[dict(r) for r in conn.execute(text(ATTEMPTS_SQL),p).mappings()]
            active=conn.execute(text("SELECT count(*) FROM sagas WHERE saga_id=ANY(CAST(:scope AS uuid[])) AND state NOT IN ('COMPLETED','COMPENSATED','MANUAL_REQUIRED')"),p).scalar_one()
            queued=conn.execute(text("SELECT count(*) FROM jobs WHERE saga_id=ANY(CAST(:scope AS uuid[])) AND status IN ('PENDING','RUNNING')"),p).scalar_one()
        warnings=[]
        for name in SERVICES:
            health=probe(self.settings.stores[name],self.engines[name])
            ready=health["status"]=="ready"
            self.samples.append({"service":name,"observed_at":now,"ready":ready,
                                 "queue_depth":queued,"active_saga_count":active})
            features,quality=aggregate(name,now,[r for r in attempts if r["service"]==name],
                                       [r for r in self.samples if r["service"]==name])
            result=predict(features,quality,ready,self.package,self.reason)
            self.outputs.append({"service":name,"window_end":now.isoformat(),"mode":result["mode"],
                                 "model_version":result["model_version"],"probability":result["probability"],
                                 "warning":result["warning"],"reason":result["reason"],"quality":quality})
            warnings.append(result["warning"])
        self.warning=any(warnings)
        self.elapsed_ms += (perf_counter()-start)*1000

    def summary(self):
        return {"enabled":self.enabled,"samples":len(self.outputs),
                "model_samples":sum(o["mode"]=="MODEL" for o in self.outputs),
                "warnings":sum(o["warning"] for o in self.outputs),
                "observation_ms":round(self.elapsed_ms,2),"observations":self.outputs}
