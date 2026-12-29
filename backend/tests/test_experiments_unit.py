"""Phase 9 paired design, safety, aggregation, export and API contracts."""
from datetime import datetime, timezone
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import MagicMock
import json
import pytest
from fastapi.testclient import TestClient
from app.config import STORES,load_settings
from app.main import create_app
from app.experiments.design import workload, workload_hash, strategy_order, STRATEGIES,choose_plan,queue_key
from app.experiments.runner import candidate_rows,should_decide
from app.experiments.metrics import summarize, report_summary, wilson, clustered_ci, paired_effects
from app.experiments.reports import build_report,write_report,read_report,list_reports
from app.experiments.cli import compose_command,isolated_env


def test_paired_workload_repeatability():
    a=workload(42,2);b=workload(42,2)
    assert a==b and workload_hash(a)==workload_hash(b)
    assert workload_hash(a)!=workload_hash(workload(43,2))
    assert all(len(batch)==9 and batch[0].scenario=="H0" for batch in a)
    assert len({c.case_id for batch in a for c in batch})==18
    assert all(c.fault_count==1 for batch in a for c in batch if c.scenario in ("F2","F6","F7","F8"))
    assert set(strategy_order(42,0,STRATEGIES))==set(STRATEGIES)

@pytest.mark.parametrize("seed,repeats,scenarios",[(-1,1,["F1"]),(1,0,["F1"]),(1,31,["F1"]),(1,1,["F1","F1"]),(1,1,["FAKE"])])
def test_invalid_workloads(seed,repeats,scenarios):
    with pytest.raises(ValueError):workload(seed,repeats,scenarios)


def plan_batch():
    return {"fresh":True,"snapshot_stable":True,"recommended_plan_id":"forward",
            "candidates":[{"plan_type":"RESUME_FORWARD","plan_id":"forward","status":"SELECTED"},
                          {"plan_type":"COMPENSATE","plan_id":"comp","status":"ELIGIBLE"},
                          {"plan_type":"RECONCILE_ONLY","plan_id":"reconcile","status":"REJECTED"}]}


@pytest.mark.parametrize("strategy,expected",[("fixed_retry",None),("fixed_saga","comp"),("proposed","forward"),
                                              ("no_predictor","forward"),("fifo_priority","forward"),("no_graph","forward"),("no_ranking","forward")])
def test_strategy_selects_only_safe_candidates(strategy,expected):
    batch=plan_batch();chosen=choose_plan(strategy,batch)
    assert (chosen["plan_id"] if chosen else None)==expected
    assert choose_plan(strategy,{**batch,"fresh":False}) is None
    assert choose_plan(strategy,{**batch,"snapshot_stable":False}) is None
    for p in batch["candidates"]:p["status"]="REJECTED"
    assert choose_plan(strategy,batch) is None


def test_rank_ablation_fixed_preference_not_recommendation():
    batch=plan_batch();batch["recommended_plan_id"]="comp"
    assert choose_plan("proposed",batch)["plan_type"]=="COMPENSATE"
    assert choose_plan("no_ranking",batch)["plan_type"]=="RESUME_FORWARD"


def qr(name,score,seen=0,contribution=0,age=2,**kw):
    from datetime import timedelta
    now=datetime(2026,1,1,tzinfo=timezone.utc)
    return {"saga_id":name,"created_at":now+timedelta(seconds=seen),"due_at":now+timedelta(seconds=seen),
            "detected_at":now,"risk_score":score,"risk_factors":{"contributions":{"dependency":contribution},"weights":{"dependency":.15}},
            "age_seconds":age,"job_status":"PENDING","state":"WAITING","version":1,"recovery_run_id":None,"incident_id":"i",**kw}


def test_queue_ablations_and_aging():
    older=qr("older",55,0,0);newer=qr("newer",60,1,15)
    assert sorted([older,newer],key=lambda r:queue_key("proposed",r))[0]==newer
    assert sorted([older,newer],key=lambda r:queue_key("fifo_priority",r))[0]==older
    assert sorted([older,newer],key=lambda r:queue_key("no_graph",r))[0]==older
    older["age_seconds"]=35
    assert sorted([older,newer],key=lambda r:queue_key("proposed",r))[0]==older


def test_queue_never_approves_running_or_terminal():
    waiting=qr("one",50)
    assert should_decide("proposed",waiting,set())
    assert not should_decide("fixed_retry",waiting,set())
    assert not should_decide("proposed",waiting,{("one",1)})
    running={**waiting,"job_status":"RUNNING","age_seconds":-2}
    assert not should_decide("proposed",running,set())
    assert candidate_rows("proposed",[running,{**waiting,"state":"COMPLETED"}],set())==[]


def result(scenario="F1",passed=True,repeat=0):
    return {"scenario":scenario,"strategy":"proposed","repeat":repeat,"case_id":str(repeat)+"-"+scenario,"verified":passed,
            "final_state":"COMPLETED" if passed else "MANUAL_REQUIRED","verification":"PASS" if passed else "UNKNOWN",
            "duplicate_effects":0 if passed else None,"refund_minor":0 if passed else None,"cancelled":False if passed else None,
            "policy_cost":.1 if passed else None,"stock_hold_ms":100 if passed else None,"detection_ms":20 if passed else None,
            "fault_observed":scenario!="H0","recovery_ms":100 if passed else None,"decision_ms":12,"decision_count":1,
            "checkout_ms":300 if passed else None,"chosen_plan":"RESUME_FORWARD" if passed else None}


def test_metrics_keep_unverified_cases_in_denominator():
    r=summarize([result(),result(passed=False,repeat=1),result("H0")])
    assert r["n"]==2 and r["verified"]==1 and r["success_rate"]==.5
    assert r["recovery"]["n"]==1 and r["unresolved"]==1 and r["unknown_final"]==1
    assert r["duplicate_observed_n"]==1 and r["healthy_verified"]==1
    assert r["success_ci95"][0]<.5<r["success_ci95"][1]
    assert summarize([])["success_rate"] is None
    assert summarize([])["recovery"]["median_ms"] is None


def test_cluster_uncertainty_and_scenario_interval():
    assert clustered_ci([result(),result("F2")])[0] is None
    ci,method=clustered_ci([result(),result("F2"),result(passed=False,repeat=1),result("F2",False,1)])
    assert ci==[0.0,1.0] and "cluster" in method
    assert wilson(0,0) is None


def test_report_atomic_export_and_untrusted_identifier(tmp_path):
    ident=str(uuid4())
    manifest={"experiment_id":ident,"seed":42,"repeats":1,"strategies":["proposed"],"scenarios":["F1"]}
    report=build_report(manifest,[result()],[],"RUNNING")
    path=write_report(report,tmp_path)
    assert read_report(ident,tmp_path)==report
    assert list_reports(tmp_path)[0]["measured_cases"]==1
    assert (path/"cases.csv").is_file() and (path/"strategies.csv").is_file()
    assert "Verified outcomes" in (path/"plots.html").read_text(encoding="utf-8")
    assert read_report("../",tmp_path) is None
    (path/"report.json").write_text("invalid",encoding="utf-8")
    assert list_reports(tmp_path)==[]


def test_report_api_reads_files_without_database(monkeypatch,tmp_path):
    ident=str(uuid4());manifest={"experiment_id":ident,"seed":42,"repeats":1,"strategies":["proposed"],"scenarios":["F1"]}
    report=build_report(manifest,[result()],[],"COMPLETED")
    write_report(report,tmp_path)
    monkeypatch.setattr("app.main.list_reports",lambda:list_reports(tmp_path))
    monkeypatch.setattr("app.main.read_report",lambda id:read_report(id,tmp_path))
    monkeypatch.setattr("app.main.RESULTS_DIR",tmp_path)
    engines={n:MagicMock() for n in STORES}
    with TestClient(create_app(load_settings(),engines)) as api:
        assert api.get("/api/v1/experiments").json()["items"][0]["experiment_id"]==ident
        assert api.get(f"/api/v1/experiments/{ident}").json()["strategies"][0]["verified"]==1
        assert api.get(f"/api/v1/experiments/{ident}/export/cases").status_code==200
        assert api.get(f"/api/v1/experiments/{ident}/export/plots").status_code==200
        assert api.get(f"/api/v1/experiments/{uuid4()}").status_code==404
        assert api.get(f"/api/v1/experiments/{ident}/export/not-allowed").status_code==422
        assert not engines["control"].connect.called


def test_generated_project_guard_and_ports(monkeypatch):
    project="dataafterlife-bench-"+uuid4().hex
    assert compose_command(project,"down","--volumes")[2:4]==["--project-name",project]
    with pytest.raises(ValueError):compose_command("dataafterlife","down","--volumes")
    monkeypatch.setattr("app.experiments.cli.load_settings",lambda:SimpleNamespace(stores={"order":SimpleNamespace(port=56431)}))
    with pytest.raises(RuntimeError):isolated_env(project)



def test_paired_effects_use_only_matched_cases():
    rows=[result(),result("F2"),{**result(passed=False),"strategy":"fixed_retry"},
          {**result("F3",passed=False),"strategy":"fixed_retry"}]
    effect=paired_effects(rows,["proposed","fixed_retry"])[0]
    assert effect["paired_n"]==1 and effect["delta_percentage_points"]==100
    assert effect["proposed_only"]==1 and effect["both_verified_n"]==0
