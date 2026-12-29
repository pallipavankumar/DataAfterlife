"""Execute paired batches using the real durable worker, service receipts and verifier."""
from time import monotonic, perf_counter, sleep
from uuid import uuid4
from dataclasses import asdict
from sqlalchemy import text
from app.coordinator import Coordinator
from app.worker import Worker
from app.faults import arm_fault, WorkerInterrupted
from app.schemas import CheckoutRequest
from app.services.commands import DomainRejected
from app.plan_store import simulate
from app.recovery import approve, decide
from app.experiments.design import PREDICTOR_STRATEGIES, TERMINAL, choose_plan, queue_key
from app.experiments.observation import Observer, scope_value
from app.experiments.measurement import measure

LEASE_SECONDS=3
BATCH_TIMEOUT_SECONDS=75
QUEUE_SQL="""
SELECT s.saga_id,s.state,s.version,s.created_at,j.status AS job_status,j.recovery_run_id,
 CASE WHEN j.status='RUNNING' THEN j.lease_until ELSE j.due_at END AS due_at,
 EXTRACT(EPOCH FROM (clock_timestamp()-CASE WHEN j.status='RUNNING' THEN j.lease_until ELSE j.due_at END)) AS age_seconds,
 i.incident_id,i.detected_at,i.risk_score,i.risk_factors
 FROM sagas s JOIN jobs j USING(saga_id)
 LEFT JOIN incidents i ON i.saga_id=s.saga_id AND i.status<>'RESOLVED'
 WHERE s.saga_id=ANY(CAST(:scope AS uuid[]))
"""

def current_rows(engines,ids):
    with engines["control"].connect() as conn:
        return [dict(r) for r in conn.execute(text(QUEUE_SQL),{"scope":scope_value(ids)}).mappings()]


def seed_case(engines,case):
    # Unique SKU per trial prevents previous strategy or simultaneous checkouts
    # altering its initial inventory or snapshot versions.
    sku="BENCH-"+uuid4().hex.upper()
    with engines["order"].begin() as conn:
        conn.execute(text("INSERT INTO products (sku,name,price_minor) VALUES (:sku,:label,:price)"),
                     {"sku":sku,"label":"Benchmark "+case.scenario,"price":case.price_minor})
    with engines["inventory"].begin() as conn:
        conn.execute(text("INSERT INTO stock (sku,available,initial_total) VALUES (:sku,:n,:n)"),
                     {"sku":sku,"n":case.initial_stock})
    return sku


def should_decide(strategy, row, attempted):
    return (strategy!="fixed_retry" and row["incident_id"] is not None and row["job_status"]!="RUNNING"
            and row["recovery_run_id"] is None and row["state"] in ("WAITING","MANUAL_REQUIRED")
            and (row["saga_id"],row["version"]) not in attempted)


def candidate_rows(strategy, rows, attempted):
    # A safe terminal plan may be considered before the next retry due time;
    # never bypass a running lease. For baseline retry only due jobs are eligible.
    result=[]
    for row in rows:
        if row["state"] in TERMINAL:
            continue
        decision=should_decide(strategy,row,attempted)
        due=row["job_status"] in ("PENDING","RUNNING") and row["age_seconds"] is not None and row["age_seconds"]>=0
        if decision or due:
            result.append(row)
    return sorted(result,key=lambda row:queue_key(strategy,row))


def run_batch(settings, engines, cases, strategy, package, model_reason, warmup_s=0):
    coordinator=Coordinator(engines)
    worker=Worker(coordinator,lease_seconds=LEASE_SECONDS)
    observer=Observer(settings,engines,package,model_reason,strategy in PREDICTOR_STRATEGIES)
    ids={}; decisions={}; attempted=set(); interruptions=0; poll_count=0
    def process(saga):
        nonlocal worker,interruptions
        try:
            return worker.process_one(saga)
        except WorkerInterrupted:
            # Actual durable commit/guard interruption; new Worker identity
            # resumes after the real lease expiration. Not an OS process crash.
            interruptions+=1
            worker=Worker(coordinator,lease_seconds=LEASE_SECONDS)
            return True
    for case in cases:
        sku=seed_case(engines,case)
        key=sku+"-benchmark-"+uuid4().hex
        if case.fault_count:
            arm_fault(engines["control"],key,case.scenario,case.fault_count,120,actor="research-benchmark")
        saga=coordinator.submit(CheckoutRequest(customer_id="demo-c001",sku=sku,quantity=case.quantity,idempotency_key=key))[0]["saga_id"]
        ids[saga]=case
        decisions[saga]={"ms":0.0,"approval_ms":0.0,"count":0,"plan":None,"errors":[],"evidence":[]}
        observer.observe(ids)
        if not process(saga):
            raise RuntimeError("Initial isolated worker could not claim its new checkout.")
        if case.scenario=="H0" and warmup_s:
            # Same wall-clock warmup for all groups; only advisory arms sample.
            end=monotonic()+warmup_s
            while monotonic()<end:
                observer.observe(ids)
                sleep(min(.5,max(0,end-monotonic())))
            observer.observe(ids)
    # Every case has been admitted and seen an initial forward dispatch before
    # competing rechecks/approved recovery decisions are scheduled.
    end=monotonic()+BATCH_TIMEOUT_SECONDS
    while monotonic()<end:
        rows=current_rows(engines,ids)
        candidates=candidate_rows(strategy,rows,attempted)
        if all(r["state"] in TERMINAL or (r["state"]=="MANUAL_REQUIRED" and not should_decide(strategy,r,attempted)) for r in rows):
            break
        observer.observe(ids)
        if not candidates:
            poll_count+=1
            sleep(.1 if observer.warning else .5)
            continue
        row=candidates[0]; saga=row["saga_id"]
        if should_decide(strategy,row,attempted):
            attempted.add((saga,row["version"]))
            d=decisions[saga];d["count"]+=1
            start=perf_counter()
            try:
                # Fixed empty history uses the documented conservative defaults
                # equally for each arm, independent of prior experiment order.
                batch=simulate(engines,row["incident_id"],history_override={},actor="research-benchmark")
                chosen=choose_plan(strategy,batch)
                d["evidence"].append({"simulation_id":str(batch["simulation_id"]),"fresh":batch["fresh"],
                    "snapshot_hash":batch["snapshot_hash"],"recommended_plan_id":str(batch["recommended_plan_id"]) if batch["recommended_plan_id"] else None,
                    "chosen_plan":chosen["plan_type"] if chosen else None,"candidates":[
                        {"plan_type":p["plan_type"],"status":p["status"],"score":float(p["score"]) if p["score"] is not None else None,
                         "reason":p["reason"]} for p in batch["candidates"]]})
            except DomainRejected as exc:
                chosen=None;d["errors"].append(exc.code)
            finally:
                d["ms"]+=(perf_counter()-start)*1000
            if chosen:
                queued=False
                start=perf_counter()
                try:
                    # Only synthetic trials seeded above. Record simulated approvals
                    # under separate benchmark identities, never a human account.
                    review = approve(engines, row["incident_id"], chosen["plan_id"], batch["snapshot_hash"],
                                     mode="request", actor="research-benchmark", reason="Synthetic trial")
                    for vote in range(review["required_votes"]):
                        decide(engines, review["request_id"], f"benchmark-reviewer-{vote+1}",
                               "approve", "Simulated benchmark decision")
                    d["plan"]=chosen["plan_type"]
                    queued=True
                except DomainRejected as exc:
                    d["errors"].append(exc.code)
                finally:
                    d["approval_ms"]+=(perf_counter()-start)*1000
                if queued:
                    continue # re-enter queue, preserve prioritization among queued plans
        # Worker enforces due time, fencing, receipt reconciliation and retry bounds.
        if row["job_status"] in ("PENDING","RUNNING") and row["age_seconds"] is not None and row["age_seconds"]>=0:
            if not process(saga):
                raise RuntimeError("Isolated due job unexpectedly lost its claim.")
    # Do not convert a timed-out run into a success or edit job/lease state.
    rows=[measure(engines,coordinator,saga,case,strategy,decisions[saga]) for saga,case in ids.items()]
    return rows,{"interruptions":interruptions,"idle_polls":poll_count,**observer.summary()}
