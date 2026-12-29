"""Actual control-store probe/forecast persistence and advisory isolation."""
from datetime import timedelta
import os,time
from uuid import uuid4
from sqlalchemy import text
from fastapi.testclient import TestClient
import pytest
from app.coordinator import Coordinator
from app.worker import Worker
from app.main import create_app
from app.prediction.monitoring import collect,list_predictions,_bucket
from app.prediction.infer import load_model
from test_checkout_postgres import lab,request
from test_worker_postgres import job
from test_prediction_unit import trained

pytestmark=[pytest.mark.integration,pytest.mark.skipif(os.getenv("DA_INTEGRATION")!="1",reason="Requires four running PostgreSQL stores.")]


def free_bucket(control):
    # Preserve any pre-existing observations made before the user stopped the monitor.
    for _ in range(12):
        with control.connect() as conn:
            now=conn.execute(text("SELECT clock_timestamp()")).scalar_one()
            occupied=conn.execute(text("SELECT 1 FROM predictions WHERE sample_bucket=:b LIMIT 1"),{"b":_bucket(now)}).first()
        if not occupied:
            return now
        time.sleep(1)
    pytest.fail("Stop the general monitor during integration tests.")


def tracked_ids(control,table):
    key={"predictions":"prediction_id","telemetry_probes":"probe_id"}[table]
    with control.connect() as conn:
        return set(conn.execute(text(f"SELECT {key} FROM {table}")).scalars())


def cleanup(control,before):
    for table,ids in before.items():
        key={"predictions":"prediction_id","telemetry_probes":"probe_id"}[table]
        added=tracked_ids(control,table)-ids
        with control.begin() as conn:
            for id in added:
                conn.execute(text(f"DELETE FROM {table} WHERE {key}=:id"),{"id":id})


def test_measured_monitor_fallback_and_no_business_mutation(lab,tmp_path):
    settings,engines,sku,_=lab
    c=Coordinator(engines)
    saga=c.submit(request(sku))[0]["saga_id"]
    assert Worker(c).process_one(saga)
    detail=c.detail(saga)
    oldjob=job(engines,saga)
    control=engines["control"]
    before={t:tracked_ids(control,t) for t in ("predictions","telemetry_probes")}
    try:
        free_bucket(control)
        records=collect(settings,engines,model_dir=tmp_path)
        assert {r["service"] for r in records}=={"order","inventory","payment"}
        assert all(r["mode"]=="DETERMINISTIC" and r["probability"] is None for r in records)
        assert all(r["data_quality"]["source"]=="MEASURED_LOCAL" for r in records)
        assert c.detail(saga)==detail and job(engines,saga)==oldjob
        with TestClient(create_app(settings,engines)) as client:
            response=client.get("/api/v1/predictions?latest=true")
            assert response.status_code==200,response.text
            assert response.json()["advisory_only"]
            assert len(response.json()["items"])==3
            assert client.post("/api/v1/admin/predictions/refresh").status_code==403
        assert len(list_predictions(engines,"payment",1,True))==1
    finally:
        cleanup(control,before)


def test_model_prediction_from_live_attempts_and_probe_fixture(lab,trained):
    settings,engines,sku,_=lab
    _,model_dir,_,_=trained
    package,_,reason=load_model(model_dir)
    assert package is not None, f"Train model with python -m app.prediction.train: {reason}"
    control=engines["control"]
    before={t:tracked_ids(control,t) for t in ("predictions","telemetry_probes")}
    try:
        # Explicit historical fixture samples establish the 60-second coverage
        # requirement without sleeping. Current probe and attempts are real.
        now=free_bucket(control)
        with control.begin() as conn:
            for service in ("order","inventory","payment"):
                for seconds in (12,22,32,42,52):
                    at=now-timedelta(seconds=seconds)
                    conn.execute(text("""
INSERT INTO telemetry_probes(probe_id,service,sample_bucket,observed_at,ready,status,latency_ms,queue_depth,active_saga_count)
VALUES (:id,:s,:b,:at,TRUE,'test_fixture',10,1,1) ON CONFLICT(service,sample_bucket) DO NOTHING
"""),{"id":uuid4(),"s":service,"b":_bucket(at),"at":at})
        c=Coordinator(engines)
        saga=c.submit(request(sku))[0]["saga_id"]
        assert Worker(c).process_one(saga)
        result=collect(settings,engines,model_dir=model_dir)
        assert all(r["mode"]=="MODEL" and 0<=r["probability"]<=1 for r in result),result
        assert all(r["data_quality"]["eligible"] for r in result)
        assert c.detail(saga)["state"]=="COMPLETED"
    finally:
        cleanup(control,before)
