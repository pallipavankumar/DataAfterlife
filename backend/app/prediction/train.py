"""Reproducible grouped temporal training and held-out evaluation."""
from datetime import datetime,timezone
from pathlib import Path
from hashlib import sha256
import argparse,json
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer,MissingIndicator
from sklearn.preprocessing import OneHotEncoder
from sklearn.pipeline import Pipeline
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import precision_score,recall_score,f1_score,average_precision_score,confusion_matrix
from app.config import ROOT
from app.prediction.features import FEATURES,NUMERIC,SCHEMA_VERSION,HORIZON_S,WINDOW_S
from app.prediction.dataset import generate,digest

DATA_DIR=ROOT/"datasets"/"generated"
MODEL_DIR=ROOT/"artifacts"/"ml"
MODEL_PROTOCOL="DA-RF-v1"
LABEL="next_30s_failure"


def pipeline(seed,depth):
    pre=ColumnTransformer([
        ("numeric",SimpleImputer(strategy="median",keep_empty_features=True),list(NUMERIC)),
        ("missing",MissingIndicator(features="all"),list(NUMERIC)),
        ("service",OneHotEncoder(handle_unknown="ignore",sparse_output=False),["service"]),
    ])
    rf=RandomForestClassifier(n_estimators=100,max_depth=depth,min_samples_leaf=6,class_weight="balanced_subsample",random_state=seed,n_jobs=2)
    return Pipeline([("preprocess",pre),("classifier",rf)])


def metrics(y,scores,threshold):
    pred=(scores>=threshold).astype(int)
    tn,fp,fn,tp=confusion_matrix(y,pred,labels=[0,1]).ravel()
    return {"windows":len(y),"positives":int(np.sum(y)),"prevalence":float(np.mean(y)),
            "precision":float(precision_score(y,pred,zero_division=0)),"recall":float(recall_score(y,pred,zero_division=0)),
            "f1":float(f1_score(y,pred,zero_division=0)),"pr_auc_average_precision":float(average_precision_score(y,scores)),
            "confusion_matrix":[[int(tn),int(fp)],[int(fn),int(tp)]],
            "false_alerts":int(fp),"false_alerts_per_100_windows":float(fp*100/len(y)),
            "false_positive_rate":float(fp/max(1,fp+tn)),"threshold":float(threshold)}


def choose_threshold(y,scores):
    # Threshold selected only from the validation group.
    candidates=np.unique(np.r_[np.linspace(.05,.95,37),.7,1.0])
    reports=[metrics(y,scores,t) for t in candidates]
    return max(reports,key=lambda m:(m["f1"],m["precision"],m["threshold"]))


def warning_lead_time(frame,faults,score,threshold):
    f=frame[["run_id","service","window_end"]].copy()
    f["warning"]=score>=threshold
    f["window_end"]=pd.to_datetime(f.window_end,utc=True)
    detected=[]
    forecastable=0
    for fault in faults.itertuples(index=False):
        onset=pd.Timestamp(fault.start_at)
        windows=f[(f.run_id==fault.run_id)&(f.service==fault.service)&
                  (f.window_end<onset)&(f.window_end>=onset-pd.Timedelta(seconds=HORIZON_S))]
        if not windows.empty:
            forecastable+=1
            alerts=windows[windows.warning]
            if not alerts.empty:
                detected.append(float((onset-alerts.window_end.min()).total_seconds()))
    return {"test_fault_onsets":len(faults),"forecastable_onsets":forecastable,"detected_onsets":len(detected),
            "event_recall":len(detected)/forecastable if forecastable else None,
            "median_lead_s":float(np.median(detected)) if detected else None,
            "mean_lead_s":float(np.mean(detected)) if detected else None}


def load_dataset(data_dir):
    data_dir=Path(data_dir)
    manifest=json.loads((data_dir/"manifest.json").read_text(encoding="utf-8"))
    if manifest["source"]!="SYNTHETIC_ONLY" or manifest["feature_schema"]!=SCHEMA_VERSION or manifest["features"]!=list(FEATURES):
        raise ValueError("Dataset schema mismatch.")
    for name,expected in manifest["hashes"].items():
        if digest(data_dir/name)!=expected:
            raise ValueError(f"Dataset checksum mismatch: {name}")
    if sha256(json.dumps(manifest["hashes"],sort_keys=True).encode()).hexdigest()!=manifest["dataset_hash"]:
        raise ValueError("Dataset manifest hash mismatch.")
    windows=pd.read_csv(data_dir/"telemetry_windows.csv")
    faults=pd.read_csv(data_dir/"faults.csv",parse_dates=["start_at","end_at"])
    # No group shared between splits; chronological groups, no overlapping windows across splits.
    split=manifest["splits"]
    sets=[set(split[key]) for key in ("train","validation","test")]
    if any(a&b for i,a in enumerate(sets) for b in sets[i+1:]) or set.union(*sets)!=set(windows.run_id):
        raise ValueError("Run split leakage or missing group.")
    parts={}
    coverage={}
    last_end=None
    for key in ("train","validation","test"):
        group=windows[windows.run_id.isin(split[key])].copy()
        ends=pd.to_datetime(group.window_end,utc=True)
        if last_end is not None and (ends.min()-last_end).total_seconds()<=WINDOW_S+HORIZON_S:
            raise ValueError("Temporal split overlap.")
        last_end=ends.max()
        eligible=group[group.quality_eligible==1].copy()
        if eligible[LABEL].nunique()!=2:
            raise ValueError(f"{key} has insufficient positive or negative labels; increase independent runs.")
        parts[key]=eligible
        coverage[key]={"runs":len(split[key]),"all_windows":len(group),"eligible_windows":len(eligible),
                       "all_positives":int(group[LABEL].sum()),"eligible_positives":int(eligible[LABEL].sum()),
                       "coverage_fraction":len(eligible)/len(group)}
    return manifest,parts,faults,coverage


def train(data_dir=DATA_DIR,model_dir=MODEL_DIR,seed=42):
    manifest,parts,faults,coverage=load_dataset(data_dir)
    tr,val,test=(parts[k] for k in ("train","validation","test"))
    X=lambda df:df[list(FEATURES)]
    y=lambda df:df[LABEL].to_numpy()
    trials=[]
    best=None
    for depth in (7,12):
        model=pipeline(seed,depth)
        model.fit(X(tr),y(tr))
        v=model.predict_proba(X(val))[:,1]
        score=choose_threshold(y(val),v)
        trials.append({"max_depth":depth,"validation":score})
        if best is None or (score["f1"],score["precision"])>(best[0]["f1"],best[0]["precision"]):
            best=(score,model,depth)
    valid,model,depth=best
    # Baseline is a threshold on observed trailing error fraction. Its score is
    # not a calibrated probability. Missing values use train-only median.
    median=float(tr.error_fraction.median())
    base_val=val.error_fraction.fillna(median).to_numpy()
    base_valid=choose_threshold(y(val),base_val)
    threshold=valid["threshold"]
    baseline_threshold=base_valid["threshold"]
    # Test is accessed only after all model/threshold decisions.
    rf_score=model.predict_proba(X(test))[:,1]
    base_score=test.error_fraction.fillna(median).to_numpy()
    test_rf=metrics(y(test),rf_score,threshold)
    test_base=metrics(y(test),base_score,baseline_threshold)
    held_faults=faults[faults.run_id.isin(manifest["splits"]["test"])]
    test_rf["lead_time"]=warning_lead_time(test,held_faults,rf_score,threshold)
    test_base["lead_time"]=warning_lead_time(test,held_faults,base_score,baseline_threshold)
    version="rf-"+sha256(f"{manifest['dataset_hash']}:{seed}:{depth}:{threshold}:{sklearn.__version__}:{MODEL_PROTOCOL}".encode()).hexdigest()[:16]
    model_dir=Path(model_dir)
    model_dir.mkdir(parents=True,exist_ok=True)
    package={"model":model,"model_version":version,"feature_schema":SCHEMA_VERSION,"features":list(FEATURES),
             "threshold":threshold,"horizon_s":HORIZON_S,"sklearn_version":sklearn.__version__}
    pending=model_dir/"model.pending.joblib"
    joblib.dump(package,pending,compress=3)
    pending.replace(model_dir/"model.joblib")
    predictions=test[["run_id","service","window_end",LABEL]].copy()
    predictions["rf_score"]=rf_score
    predictions["rf_warning"]=(rf_score>=threshold).astype(int)
    predictions["baseline_score"]=base_score
    predictions["baseline_warning"]=(base_score>=baseline_threshold).astype(int)
    predictions.to_csv(model_dir/"heldout_predictions.csv",index=False,float_format="%.8f")
    names=model.named_steps["preprocess"].get_feature_names_out()
    importance=pd.DataFrame({"feature":names,"importance":model.named_steps["classifier"].feature_importances_}).sort_values("importance",ascending=False)
    importance.to_csv(model_dir/"feature_importance.csv",index=False,float_format="%.8f")
    report={"model_version":version,"protocol":MODEL_PROTOCOL,"source":"SYNTHETIC_ONLY","generated_at":datetime.now(timezone.utc).isoformat(),
            "dataset_hash":manifest["dataset_hash"],"generator_seed":manifest["seed"],"training_seed":seed,
            "feature_schema":SCHEMA_VERSION,"features":list(FEATURES),"window_s":WINDOW_S,"horizon_s":HORIZON_S,
            "sklearn_version":sklearn.__version__,"threshold":threshold,"selected_max_depth":depth,
            "model_sha256":digest(model_dir/"model.joblib"),"splits":manifest["splits"],"coverage":coverage,
            "validation_trials":trials,"baseline_validation":base_valid,"baseline_train_median":median,
            "heldout":{"random_forest":test_rf,"error_rate_threshold":test_base},
            "notes":["Strict run-level chronological split; preprocessing trained on train only.",
                     "Low-quality windows excluded from model scoring; deterministic fallback handles them.",
                     "PR-AUC reported as average precision; probability not calibrated.",
                     "Synthetic-only results do not establish production failure prediction performance."]}
    temp=model_dir/"manifest.pending.json"
    temp.write_text(json.dumps(report,indent=2),encoding="utf-8")
    temp.replace(model_dir/"manifest.json")
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--runs",type=int,default=100)
    parser.add_argument("--checkouts",type=int,default=100)
    parser.add_argument("--reuse-data",action="store_true")
    args=parser.parse_args()
    if not args.reuse_data:
        m=generate(DATA_DIR,args.seed,args.runs,args.checkouts)
        print(json.dumps({"dataset":m["row_counts"],"positive_windows":m["positive_windows"],"hash":m["dataset_hash"]},indent=2),flush=True)
    report=train(DATA_DIR,MODEL_DIR,args.seed)
    print(json.dumps({"model_version":report["model_version"],"coverage":report["coverage"],"heldout":report["heldout"]},indent=2))


if __name__=="__main__":
    main()
