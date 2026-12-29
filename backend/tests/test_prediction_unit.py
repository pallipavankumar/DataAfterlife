"""ML dataset, training, inference, temporal isolation and API contracts."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import json
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from app.prediction.features import aggregate,future_label,FEATURES,NUMERIC
from app.prediction.dataset import simulate_run,grouped_split,generate
from app.prediction.train import train,load_dataset,pipeline,LABEL
from app.prediction.infer import load_model,predict
from app.main import create_app
from app.config import load_settings

T=datetime(2025,1,1,0,1,tzinfo=timezone.utc)


def rows():
    events=[{"observed_at":T-timedelta(seconds=20),"outcome":"SUCCEEDED","latency_ms":50,"attempt_no":1,"error_code":None},
            {"observed_at":T-timedelta(seconds=10),"outcome":"UNKNOWN","latency_ms":150,"attempt_no":2,"error_code":"DB_TIMEOUT"},
            {"observed_at":T+timedelta(seconds=1),"outcome":"FAILED","latency_ms":9000,"attempt_no":3,"error_code":"DB_DEADLOCK"},
            {"observed_at":T-timedelta(seconds=60),"outcome":"FAILED","latency_ms":5000,"attempt_no":1,"error_code":"DB_DEADLOCK"}]
    probes=[{"observed_at":T-timedelta(seconds=n),"ready":True,"queue_depth":2,"active_saga_count":1} for n in (0,10,20,30,40,50)]
    return events,probes


def test_trailing_window_no_future_or_left_boundary():
    e,p=rows()
    f,q=aggregate("order",T,e,p)
    assert f["request_count"]==2 and f["error_fraction"]==.5
    assert f["timeout_fraction"]==.5 and f["deadlock_count"]==0
    assert f["retry_count"]==1 and f["p95_latency_ms"]==pytest.approx(145)
    assert q["eligible"] and q["coverage_s"]==50
    assert aggregate("order",T,e[:2],p)==(f,q)


def test_future_label_only_new_onsets():
    assert future_label(T,[T-timedelta(seconds=1),T])==0
    assert future_label(T,[T+timedelta(seconds=30)])==1
    assert future_label(T,[T+timedelta(seconds=31)])==0


def test_seeded_runs_reproducible():
    assert simulate_run(0,42,30)==simulate_run(0,42,30)
    assert simulate_run(0,42,30)!=simulate_run(1,42,30)
    tx,ev,fault,probes,windows=simulate_run(2,42,30)
    assert len(tx)==30 and len(windows)==192
    assert all(set(FEATURES)<=set(w) for w in windows)
    assert all(not set(w)&{"fault_type","start_at","stress","fault_id"} for w in windows)


def test_grouped_temporal_split():
    split=grouped_split(100)
    assert [len(split[k]) for k in ("train","validation","test")]==[70,15,15]
    assert not set(split["train"])&set(split["test"])
    assert max(split["train"])<min(split["validation"])<min(split["test"])


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    root=tmp_path_factory.mktemp("ml")
    data=root/"data"
    model=root/"model"
    m=generate(data,seed=81,runs=20,checkouts=40)
    report=train(data,model,seed=81)
    return data,model,m,report


def test_actual_training_artifacts_and_test_metrics(trained):
    data,model,m,report=trained
    assert m["row_counts"]["transactions.csv"]==800
    assert report["dataset_hash"]==m["dataset_hash"]
    for name in ("random_forest","error_rate_threshold"):
        test=report["heldout"][name]
        assert test["positives"]>0 and 0<=test["f1"]<=1
        assert sum(sum(r) for r in test["confusion_matrix"])==test["windows"]
        assert test["lead_time"]["detected_onsets"]<=test["lead_time"]["forecastable_onsets"]
    pkg,meta,reason=load_model(model)
    assert pkg is not None and reason is None
    assert meta["source"]=="SYNTHETIC_ONLY"
    _,parts,_,_=load_dataset(data)
    fitted=pkg["model"].named_steps["preprocess"].named_transformers_["numeric"].statistics_
    assert np.allclose(fitted,parts["train"][list(NUMERIC)].median().fillna(0).to_numpy())
    assert not set(parts["train"].run_id)&set(parts["test"].run_id)


def test_model_imputation_and_inference(trained):
    _,model,_,_=trained
    package,_,reason=load_model(model)
    e,p=rows()
    f,q=aggregate("payment",T,e,p)
    f["p95_latency_ms"]=None
    result=predict(f,q,True,package,reason)
    assert result["mode"]=="MODEL"
    assert 0<=result["probability"]<=1
    assert result["model_version"]==package["model_version"]


def test_missing_and_stale_model_fail_closed(trained,tmp_path):
    _,model,_,report=trained
    assert load_model(tmp_path)[2]=="MODEL_NOT_FOUND"
    when=datetime.fromisoformat(report["generated_at"])+timedelta(days=31)
    assert load_model(model,when)[2]=="MODEL_STALE"


def test_checksum_corruption_fail_closed(trained,tmp_path):
    _,model,_,_=trained
    (tmp_path/"manifest.json").write_bytes((model/"manifest.json").read_bytes())
    (tmp_path/"model.joblib").write_bytes(b"not a trusted artifact")
    assert load_model(tmp_path)[2]=="MODEL_CHECKSUM_MISMATCH"


def test_dataset_hash_rejects_corruption(trained,tmp_path):
    data,_,_,_=trained
    import shutil
    copy=tmp_path/"data"
    shutil.copytree(data,copy)
    with (copy/"events.csv").open("a") as f:
        f.write("tampered")
    with pytest.raises(ValueError,match="checksum"):
        load_dataset(copy)


def test_low_quality_fallback_no_probability():
    f,q=aggregate("inventory",T,[],[])
    assert not q["eligible"] and f["p95_latency_ms"] is None
    result=predict(f,q,False,None,"MODEL_NOT_FOUND")
    assert result["mode"]=="DETERMINISTIC" and result["probability"] is None
    assert result["observed_warning"] and result["warning"]
    assert result["reason"]=="INSUFFICIENT_OR_STALE_TELEMETRY"


def test_healthy_high_load_not_automatic_health_failure():
    events,probes=rows()
    events=[{**events[0],"observed_at":T-timedelta(seconds=i%59)} for i in range(150)]
    f,q=aggregate("order",T,events,probes)
    result=predict(f,q,True,None,"MODEL_NOT_FOUND")
    assert result["probability"] is None and result["warning"] is False
    assert result["reason"]=="MODEL_NOT_FOUND"


def test_policy_horizon_mismatch_fallback(trained):
    _,model,_,_=trained
    package,_,_=load_model(model)
    f,q=aggregate("payment",T,*rows())
    result=predict(f,q,True,package,policy_horizon=60)
    assert result["mode"]=="DETERMINISTIC" and result["probability"] is None
    assert result["reason"]=="POLICY_HORIZON_MISMATCH"


def test_api_refresh_admin_gate_and_schema():
    app=create_app(load_settings())
    with TestClient(app) as client:
        assert client.post("/api/v1/admin/predictions/refresh").status_code==403
        assert client.get("/api/v1/predictions?service=invalid").status_code==422
        schema=client.get("/openapi.json").json()["paths"]
        assert "/api/v1/model" in schema and "/api/v1/predictions" in schema
