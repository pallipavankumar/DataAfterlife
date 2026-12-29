"""Real-store smoke checks for experiment orchestration using disposable test SKUs.
Run only with DA_INTEGRATION=1 and normal worker stopped."""
import os
import pytest
from app.experiments.design import Case
from app.experiments.runner import run_batch
from test_checkout_postgres import lab

pytestmark=[pytest.mark.integration,pytest.mark.skipif(os.getenv("DA_INTEGRATION")!="1",reason="Requires four running PostgreSQL stores.")]

@pytest.mark.parametrize("strategy,scenario,expected",[
    ("fixed_retry","F6","MANUAL_REQUIRED"),
    ("fixed_saga","F6","COMPENSATED"),
    ("proposed","F8","COMPENSATED"),
    ("proposed","F2","COMPLETED"),
])
def test_real_experiment_runner(lab,monkeypatch,strategy,scenario,expected):
    settings,engines,sku,_=lab
    monkeypatch.setattr("app.experiments.runner.seed_case",lambda engines,case:sku)
    cases=[Case("00-"+scenario,0,scenario,1,1,12345,1)]
    rows,observation=run_batch(settings,engines,cases,strategy,None,"TEST_MODEL_UNAVAILABLE")
    row=rows[0]
    assert row["final_state"]==expected,row
    assert row["verified"] is (expected!="MANUAL_REQUIRED"),row
    assert row["duplicate_effects"]==0
    assert row["detection_ms"] is not None
    if scenario=="F8":
        assert observation["interruptions"]==1
        assert row["refund_minor"]==12345
