"""Seeded synthetic workload and fault simulator; never writes to live stores."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from hashlib import sha256
import json
import numpy as np
import pandas as pd
from app.prediction.features import SERVICES,FEATURES,NUMERIC,WINDOW_S,HORIZON_S,STRIDE_S,SCHEMA_VERSION,aggregate,future_label

GENERATOR_VERSION="synthetic-v1"
EPOCH=datetime(2025,1,1,tzinfo=timezone.utc)
DURATION=720
OPERATIONS=(("order","CREATE_ORDER"),("inventory","RESERVE_STOCK"),("payment","CAPTURE_PAYMENT"),("order","CONFIRM_ORDER"),("inventory","COMMIT_STOCK"))
FILES=("transactions.csv","events.csv","faults.csv","probes.csv","telemetry_windows.csv")


def digest(path):
    with Path(path).open("rb") as f:
        return sha256(f.read()).hexdigest()


def simulate_run(index,seed,checkouts,duration=DURATION):
    rng=np.random.default_rng(np.random.SeedSequence([seed,index]))
    rid=f"run-{index:04d}"
    start=EPOCH+timedelta(days=index)
    def stamp(seconds):
        return start+timedelta(seconds=float(seconds))
    # Independent run-level background intensity and burst schedule.
    base_load=rng.uniform(.2,.8)
    arrivals=np.sort(rng.uniform(1,duration-12,checkouts))
    burst_center=rng.uniform(100,duration-100)
    burst_mask=rng.random(checkouts)<.22
    arrivals[burst_mask]=np.clip(rng.normal(burst_center,28,burst_mask.sum()),1,duration-12)
    arrivals.sort()
    state={}
    faults=[]
    probes=[]
    # Latent stochastic pressure creates noisy precursors, but healthy bursts,
    # sudden faults, and missed readings prevent a perfect synthetic predictor.
    for service in SERVICES:
        stress=rng.uniform(.0,.35)
        active_until=-1
        cooldown=-1
        fault_kind=None
        profile=[]
        for t in range(0,duration+5,5):
            load=base_load+.75*np.exp(-((t-burst_center)/40)**2)+rng.normal(0,.12)
            stress=float(np.clip(.86*stress+.14*max(0,load-.35)+rng.normal(0,.18)+(rng.random()<.035)*rng.uniform(.25,.85),0,1.5))
            if t>=active_until and t>=cooldown and 15<=t<duration-15:
                hazard=.004+.10/(1+np.exp(-5*(stress-.75)))
                if rng.random()<hazard:
                    fault_kind=str(rng.choice(["TIMEOUT","UNAVAILABLE","DEADLOCK"],p=[.45,.35,.20]))
                    length=int(rng.choice([10,15,20,25,30,35]))
                    active_until=t+length
                    cooldown=active_until+15
                    faults.append({"run_id":rid,"service":service,"fault_id":f"{rid}-{service}-{t}",
                                   "fault_type":fault_kind,"start_at":stamp(t),"end_at":stamp(active_until),
                                   "injected":True,"seed":seed})
            failure=fault_kind if t<active_until else None
            profile.append((max(0,load),stress,failure))
            if rng.random()>.09:
                # Missing probes are absent; an actual unsuccessful probe is false.
                ready=not (failure=="UNAVAILABLE" and rng.random()<.88 or rng.random()<.012)
                probes.append({"run_id":rid,"service":service,"observed_at":stamp(t),"ready":ready,
                               "queue_depth":max(0,round(3*load+4*stress+rng.normal(0,2))),
                               "active_saga_count":max(0,round(10*load+4*stress+rng.normal(0,3)))})
        state[service]=profile
    events=[]
    transactions=[]
    for number,t in enumerate(arrivals):
        saga=f"{rid}-checkout-{number:04d}"
        sku=str(rng.choice(["PHONE-01","HEADSET-01","LAPTOP-01"]))
        qty=int(rng.choice([1,2,3],p=[.78,.19,.03]))
        amount=qty*{"PHONE-01":1500000,"HEADSET-01":249900,"LAPTOP-01":5500000}[sku]
        now=float(t)
        encountered=None
        result="COMPLETED_SYNTHETIC"
        for service,operation in OPERATIONS:
            succeeded=False
            for attempt in (1,2):
                load,stress,failure=state[service][min(len(state[service])-1,int(now//5))]
                if failure and rng.random()<.75:
                    code={"TIMEOUT":"DB_TIMEOUT","UNAVAILABLE":"SERVICE_UNAVAILABLE","DEADLOCK":"DB_DEADLOCK"}[failure]
                elif rng.random()<min(.24,.015+.09*max(0,stress-.15)+.025*max(0,load-.7)):
                    code=str(rng.choice(["DB_TIMEOUT","DB_DEADLOCK","DB_SERIALIZATION"],p=[.6,.15,.25]))
                else:
                    code=None
                latency=round(max(5,rng.lognormal(np.log(32+70*stress+25*load),.45)+(650 if code=="DB_TIMEOUT" else 0)))
                now=min(duration,now+latency/1000)
                events.append({"run_id":rid,"saga_id":saga,"service":service,"operation":operation,"observed_at":stamp(now),
                               "attempt_no":attempt,"outcome":"UNKNOWN" if code else "SUCCEEDED","error_code":code,"latency_ms":latency})
                if not code:
                    succeeded=True
                    break
                encountered=code
                now+=float(rng.uniform(.6,1.8))
            if not succeeded:
                result="INTERRUPTED_SYNTHETIC"
                break
        transactions.append({"run_id":rid,"saga_id":saga,"start_at":stamp(t),"end_at":stamp(now),
                             "sku":sku,"quantity":qty,"amount_minor":amount,"synthetic_outcome":result,"encountered_error":encountered})
    windows=[]
    for service in SERVICES:
        ev=[x for x in events if x["service"]==service]
        pr=[x for x in probes if x["service"]==service]
        onsets=[x["start_at"] for x in faults if x["service"]==service]
        for t in range(WINDOW_S,duration-HORIZON_S+1,STRIDE_S):
            end=stamp(t)
            f,q=aggregate(service,end,ev,pr)
            windows.append({"run_id":rid,"window_end":end,**f,"sample_count":q["sample_count"],
                            "coverage_s":q["coverage_s"],"quality_eligible":int(q["eligible"]),
                            "next_30s_failure":future_label(end,onsets)})
    return transactions,events,faults,probes,windows


def grouped_split(runs):
    if runs<20:
        raise ValueError("At least 20 independent runs are required.")
    ids=[f"run-{i:04d}" for i in range(runs)]
    train,validation=int(.70*runs),int(.85*runs)
    return {"train":ids[:train],"validation":ids[train:validation],"test":ids[validation:]}


def generate(output,seed=42,runs=100,checkouts=100):
    if not 20<=runs<=1000 or not 20<=checkouts<=1000 or not 0<=seed<2**32:
        raise ValueError("Use 20–1000 runs/checkouts and an unsigned 32-bit seed.")
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    all_rows=[[],[],[],[],[]]
    for index in range(runs):
        for bucket,rows in zip(all_rows,simulate_run(index,seed,checkouts)):
            bucket.extend(rows)
    hashes={}
    for name,rows in zip(FILES,all_rows):
        frame=pd.DataFrame(rows)
        frame.to_csv(output/name,index=False,float_format="%.8f",lineterminator="\n")
        hashes[name]=digest(output/name)
    features=pd.DataFrame(all_rows[-1])
    manifest={"generator_version":GENERATOR_VERSION,"feature_schema":SCHEMA_VERSION,"source":"SYNTHETIC_ONLY",
              "seed":seed,"runs":runs,"checkouts_per_run":checkouts,"duration_s":DURATION,
              "window_s":WINDOW_S,"horizon_s":HORIZON_S,"stride_s":STRIDE_S,"features":list(FEATURES),
              "row_counts":{name:len(rows) for name,rows in zip(FILES,all_rows)},"hashes":hashes,
              "dataset_hash":sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest(),
              "splits":grouped_split(runs),"positive_windows":int(features.next_30s_failure.sum()),
              "missing_values":{k:int(features[k].isna().sum()) for k in NUMERIC},
              "note":"Simulated workload and stochastic fault onsets, not real server observations or recovery benchmark."}
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    return manifest
