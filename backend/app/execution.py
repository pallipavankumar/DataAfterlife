"""Lease-fenced execution of an approved, server-ranked recovery plan."""
import json
from time import perf_counter
from uuid import UUID, uuid4, uuid5
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.coordinator import workflow_commands, _event
from app.services.commands import DomainRejected, Command
from app.snapshot import json_copy
from app.live_verification import read_progress, terminal_result
from app.faults import invoke, consume_fault, InjectedFault
from app.planner import SimulationRejected


def load_run(conn, run_id):
    return dict(conn.execute(text("""
SELECT r.*,p.plan_type,p.action_list,s.snapshot_json
FROM recovery_runs r JOIN recovery_plans p USING(plan_id)
JOIN recovery_simulations s USING(simulation_id) WHERE r.run_id=:r
"""), {"r":run_id}).mappings().one())


def actions_for(conn, run):
    return [dict(r) for r in conn.execute(text(
        "SELECT * FROM recovery_actions WHERE plan_id=:p ORDER BY ordinal"), {"p":run["plan_id"]}).mappings()]


def policy_check(conn, run):
    conn.execute(text("SELECT incident_id FROM incidents WHERE incident_id=:i FOR UPDATE"), {"i":run["incident_id"]})
    version = conn.execute(text("SELECT policy_version FROM active_policy WHERE singleton=1 FOR SHARE")).scalar_one()
    if version != run["policy_version"]:
        raise DomainRejected("POLICY_CHANGED")


def _state(conn, run, state):
    conn.execute(text("UPDATE sagas SET state=:state,version=version+1,updated_at=clock_timestamp() WHERE saga_id=:s"),
                 {"state":state,"s":run["saga_id"]})


def finish(worker, conn, lease, run, state, code=None, verification=None, *, deferred=False):
    target = verification["target"] if state=="VERIFIED" else "WAITING" if deferred else "MANUAL_REQUIRED"
    _state(conn, run, target)
    incident_status = "RESOLVED" if state=="VERIFIED" else "WAITING" if deferred else "MANUAL_REQUIRED"
    conn.execute(text("""
UPDATE incidents SET status=:status,error_type=COALESCE(:code,error_type),
resolved_at=CASE WHEN :status='RESOLVED' THEN clock_timestamp() ELSE NULL END WHERE incident_id=:i
"""), {"status":incident_status,"code":code,"i":run["incident_id"]})
    conn.execute(text("UPDATE recovery_runs SET state=:state,error_code=:code,verification=CAST(:v AS jsonb),finished_at=clock_timestamp() WHERE run_id=:r"),
                 {"state":state,"code":code,"v":json.dumps(verification),"r":run["run_id"]})
    status = "EXECUTED" if state in ("VERIFIED","DEFERRED") or (state=="MANUAL_REQUIRED" and run["plan_type"]=="MANUAL_REQUIRED") else "STALE"
    conn.execute(text("UPDATE recovery_plans SET status=:status WHERE plan_id=:p"), {"status":status,"p":run["plan_id"]})
    # Clearing the job binding is safe only at a durable run end. Partial
    # compensation never falls back into the normal checkout worker.
    conn.execute(text("UPDATE jobs SET recovery_run_id=NULL WHERE job_id=:j"), {"j":lease.job_id})
    worker._release(conn, lease, "DONE" if state=="VERIFIED" else "PENDING" if deferred else "FAILED", 1 if deferred else 0)
    _event(conn,lease.saga_id,"control","RECOVERY_FINISHED",state,{"run_id":str(run["run_id"]),"error_code":code,"verification":verification},error=code)
    conn.execute(text("INSERT INTO audit_log(audit_id,actor,action,subject_id,before_after,policy_version,result) "
                      "VALUES (:id,'recovery-worker','FINISH_RECOVERY',:subject,CAST(:d AS jsonb),:policy,:state)"),
                 {"id":uuid4(),"subject":str(run["run_id"]),"d":json.dumps({"state":state,"error_code":code,"verification":verification}),
                  "policy":run["policy_version"],"state":state})


def pause(worker,conn,lease,run,code):
    from app.worker import MAX_RECHECKS, retry_delay
    count = conn.execute(text("UPDATE jobs SET rechecks=rechecks+1 WHERE job_id=:j RETURNING rechecks"),{"j":lease.job_id}).scalar_one()
    if count>MAX_RECHECKS or worker._expired(conn,lease):
        finish(worker,conn,lease,run,"MANUAL_REQUIRED","RECOVERY_RECHECK_EXHAUSTED")
        return
    _state(conn,run,"WAITING")
    conn.execute(text("UPDATE recovery_runs SET state='WAITING',error_code=:c WHERE run_id=:r"),{"c":code,"r":run["run_id"]})
    conn.execute(text("UPDATE incidents SET status='WAITING',error_type=:c WHERE incident_id=:i"),{"c":code,"i":run["incident_id"]})
    worker._release(conn,lease,"PENDING",retry_delay(count))
    _event(conn,lease.saga_id,"control","RECOVERY_WAIT","WAITING",{"reason":code,"run_id":str(run["run_id"]),"rechecks":count},error=code)


def prove(worker,conn,lease,run):
    snap = run["snapshot_json"]["data"]
    frozen = snap["control"]["saga"]["request_json"]
    journal = {a["action_type"]:a["state"] for a in actions_for(conn,run) if a["action_json"]["mode"]=="DOMAIN_WRITE"}
    return read_progress(worker.coordinator.engines,lease.saga_id,frozen,snap["stores"],run["action_list"],journal,lease.token)


def step_ack(worker,conn,lease,command,receipt):
    step = conn.execute(text("SELECT step_id FROM saga_steps WHERE saga_id=:s AND step_name=:a"),
                        {"s":lease.saga_id,"a":command.action}).scalar_one_or_none()
    if step is not None:
        worker._close_interrupted_attempt(conn,step)
        conn.execute(text("UPDATE saga_steps SET state='SUCCEEDED',last_error=NULL,updated_at=clock_timestamp() WHERE step_id=:s"),{"s":step})
    _event(conn,lease.saga_id,receipt["service"],command.action,"SUCCEEDED",{"receipt":receipt,"status":"RECOVERY_RECONCILED"},
           event_id=UUID(receipt["event_id"]))


def ack(worker,conn,lease,run,row,command,receipt):
    conn.execute(text("UPDATE recovery_actions SET state='SUCCEEDED',result_json=CAST(:v AS jsonb),updated_at=clock_timestamp() WHERE action_id=:id"),
                 {"v":json.dumps(receipt),"id":row["action_id"]})
    conn.execute(text("UPDATE step_attempts SET outcome='SUCCEEDED',finished_at=clock_timestamp(),"
                      "latency_ms=GREATEST(0,CAST(EXTRACT(EPOCH FROM (clock_timestamp()-started_at))*1000 AS INTEGER)),"
                      "evidence=CAST(:v AS jsonb) WHERE attempt_id IN (SELECT attempt_id FROM recovery_attempts WHERE action_id=:id) AND finished_at IS NULL"),
                 {"v":json.dumps(receipt),"id":row["action_id"]})
    conn.execute(text("UPDATE recovery_attempts SET outcome='SUCCEEDED',finished_at=clock_timestamp(),"
                      "latency_ms=GREATEST(0,CAST(EXTRACT(EPOCH FROM (clock_timestamp()-started_at))*1000 AS INTEGER)),"
                      "evidence=CAST(:v AS jsonb) WHERE action_id=:id AND finished_at IS NULL"),
                 {"v":json.dumps(receipt),"id":row["action_id"]})
    step_ack(worker,conn,lease,command,receipt)
    conn.execute(text("UPDATE jobs SET rechecks=0 WHERE job_id=:j"),{"j":lease.job_id})


def process_recovery(worker,lease,run_id):
    from app.worker import MAX_ATTEMPTS, MAX_RECHECKS
    with worker.guard(lease) as conn:
        run = load_run(conn,run_id)
        try:
            policy_check(conn,run)
            if run["plan_type"] in ("WAIT_AND_RECHECK","MANUAL_REQUIRED"):
                if run["plan_type"]=="WAIT_AND_RECHECK" and not worker._expired(conn,lease):
                    count = conn.execute(text("UPDATE jobs SET rechecks=rechecks+1 WHERE job_id=:j RETURNING rechecks"),{"j":lease.job_id}).scalar_one()
                    if count<=MAX_RECHECKS:
                        finish(worker,conn,lease,run,"DEFERRED","RECHECK_SCHEDULED",deferred=True)
                        return
                finish(worker,conn,lease,run,"MANUAL_REQUIRED","OPERATOR_REVIEW_REQUIRED")
                return
            if worker._expired(conn,lease):
                raise DomainRejected("DEADLINE_EXPIRED")
            for service in worker.coordinator.services.values():
                service.advance_fence(lease.saga_id,lease.token)
            if run["started_at"] is None:
                # Scheduling alters job/saga state, but cannot authorize a new
                # forward fact. Check original immutable request and step evidence.
                actual = conn.execute(text("SELECT request_json FROM sagas WHERE saga_id=:s"),{"s":lease.saga_id}).scalar_one()
                steps = conn.execute(text("SELECT step_name,state,command_id,attempt_count,last_error FROM saga_steps "
                                          "WHERE saga_id=:s ORDER BY step_name"),{"s":lease.saga_id}).mappings().all()
                control = run["snapshot_json"]["data"]["control"]
                if actual!=control["saga"]["request_json"] or json_copy([dict(s) for s in steps])!=control["steps"]:
                    raise DomainRejected("STALE_PLAN")
                prove(worker,conn,lease,run)
                # Create action intents only after the first fresh check.
                for index,a in enumerate(run["action_list"]):
                    cid = UUID(a["command_id"]) if a["mode"]=="DOMAIN_WRITE" else uuid5(run_id,f"read:{index}")
                    conn.execute(text("INSERT INTO recovery_actions(action_id,plan_id,command_id,action_type,target_service,state,ordinal,action_json) "
                                      "VALUES (:id,:plan,:command,:action,:service,'PENDING',:n,CAST(:d AS jsonb))"),
                                 {"id":uuid4(),"plan":run["plan_id"],"command":cid,"action":a["action"],"service":a["service"],"n":index,"d":json.dumps(a)})
                conn.execute(text("UPDATE recovery_runs SET state='RUNNING',started_at=clock_timestamp() WHERE run_id=:r"),{"r":run_id})
            else:
                prove(worker,conn,lease,run)
                conn.execute(text("UPDATE recovery_runs SET state='RUNNING' WHERE run_id=:r"),{"r":run_id})
            _state(conn,run,"RECOVERING")
        except SQLAlchemyError:
            pause(worker,conn,lease,run,"RECOVERY_READ_UNAVAILABLE")
            return
        except (DomainRejected, SimulationRejected) as exc:
            finish(worker,conn,lease,run,"STALE" if run["started_at"] is None else "MANUAL_REQUIRED",getattr(exc,"code","PROJECTION_CONFLICT"))
            return
    for index,a in enumerate(run["action_list"]):
        with worker.guard(lease) as conn:
            run = load_run(conn,run_id)
            row = actions_for(conn,run)[index]
            if row["state"]=="SUCCEEDED":
                continue
            try:
                policy_check(conn,run)
                if worker._expired(conn,lease):
                    raise DomainRejected("DEADLINE_EXPIRED")
                facts, observed = prove(worker,conn,lease,run)
                frozen = run["snapshot_json"]["data"]["control"]["saga"]["request_json"]
                action = a["action"]
                if action.startswith("VERIFY_"):
                    # Double-read authoritative facts under the same lease and
                    # service fences. Any version/fact change is not PASS.
                    facts2, observed2 = prove(worker,conn,lease,run)
                    complete = all(r["state"]=="SUCCEEDED" for r in actions_for(conn,run)[:index])
                    if facts!=facts2 or observed!=observed2 or not complete:
                        raise DomainRejected("VERIFICATION_CHANGED")
                    verification = terminal_result(facts,frozen,run["plan_type"]=="COMPENSATE",complete)
                    if verification["result"]!="PASS":
                        _event(conn,lease.saga_id,"control",action,verification["result"],verification)
                        finish(worker,conn,lease,run,"MANUAL_REQUIRED","SEMANTIC_MISMATCH",verification)
                        return
                    if run["plan_type"]=="COMPENSATE":
                        initial = run["snapshot_json"]["data"]["stores"]
                        applied = {name for st in initial.values() for name,r in st["receipts"].items() if r["status"]=="APPLIED"}
                        for _,cmd in workflow_commands(lease.saga_id,frozen):
                            conn.execute(text("UPDATE saga_steps SET state=CASE WHEN :applied THEN 'COMPENSATED' ELSE state END,"
                                              "last_error=CASE WHEN :applied THEN NULL ELSE 'NOT_APPLICABLE_COMPENSATED' END,updated_at=clock_timestamp() "
                                              "WHERE saga_id=:s AND step_name=:a"),{"applied":cmd.action in applied,"s":lease.saga_id,"a":cmd.action})
                    else:
                        succeeded = conn.execute(text("SELECT count(*) FROM saga_steps WHERE saga_id=:s AND state='SUCCEEDED'"),{"s":lease.saga_id}).scalar_one()
                        if succeeded!=5:
                            raise DomainRejected("FORWARD_STEPS_NOT_RECONCILED")
                    _event(conn,lease.saga_id,"control",action,verification["result"],verification)
                    conn.execute(text("UPDATE recovery_actions SET state='SUCCEEDED',result_json=CAST(:v AS jsonb) WHERE action_id=:id"),
                                 {"v":json.dumps(verification),"id":row["action_id"]})
                    finish(worker,conn,lease,run,"VERIFIED",verification=verification)
                    return
                if action=="RECONCILE_RECEIPT":
                    service,command = next((s,c) for s,c in workflow_commands(lease.saga_id,frozen) if c.action==a["step"])
                    receipt = worker.coordinator.services[service].reconcile_receipt(command,lease.token)
                    if receipt is None:
                        raise DomainRejected("RECEIPT_MISSING")
                    ack(worker,conn,lease,run,row,command,receipt)
                    continue
                command = Command(lease.saga_id,action,a["payload"],a["expected_version"])
                service = worker.coordinator.services[a["service"]]
                # A restarted worker acknowledges previously committed effects
                # before considering any new dispatch.
                receipt = service.reconcile_receipt(command,lease.token)
                if receipt:
                    if action not in observed:
                        raise DomainRejected("UNPROVEN_RECEIPT")
                    ack(worker,conn,lease,run,row,command,receipt)
                    continue
                if action in observed:
                    raise DomainRejected("RECEIPT_CHANGED")
                step = conn.execute(text("SELECT step_id,attempt_count FROM saga_steps WHERE saga_id=:s AND step_name=:a"),{"s":lease.saga_id,"a":action}).mappings().one_or_none()
                if row["attempts"]>=MAX_ATTEMPTS or (step and step["attempt_count"]>=MAX_ATTEMPTS):
                    raise DomainRejected("RECOVERY_RETRY_LIMIT")
                # Close interrupted attempts only after fenced receipt reconciliation.
                conn.execute(text("UPDATE recovery_attempts SET outcome='UNKNOWN',finished_at=clock_timestamp(),"
                                  "evidence='{\"error_code\":\"INTERRUPTED\"}' WHERE action_id=:id AND finished_at IS NULL"),{"id":row["action_id"]})
                attempt=uuid4()
                conn.execute(text("UPDATE recovery_actions SET state='DISPATCHED',attempts=attempts+1,updated_at=clock_timestamp() WHERE action_id=:id"),{"id":row["action_id"]})
                conn.execute(text("INSERT INTO recovery_attempts(attempt_id,action_id) VALUES (:attempt,:id)"),{"attempt":attempt,"id":row["action_id"]})
                if step:
                    worker._close_interrupted_attempt(conn,step["step_id"])
                    conn.execute(text("UPDATE saga_steps SET state='DISPATCHED',attempt_count=attempt_count+1 WHERE step_id=:id"),{"id":step["step_id"]})
                    conn.execute(text("INSERT INTO step_attempts(attempt_id,step_id) VALUES (:a,:s)"),{"a":attempt,"s":step["step_id"]})
                fault = consume_fault(conn,lease.saga_id,action)
                _event(conn,lease.saga_id,a["service"],action,"DISPATCHED",{"run_id":str(run_id),"command_id":str(command.id),"attempt_id":str(attempt),"fencing_token":lease.token})
            except SQLAlchemyError:
                pause(worker,conn,lease,run,"RECOVERY_READ_UNAVAILABLE")
                return
            except (DomainRejected,SimulationRejected) as exc:
                finish(worker,conn,lease,run,"MANUAL_REQUIRED",getattr(exc,"code","PROJECTION_CONFLICT"))
                return
        # The control intent above is committed before this remote call.
        with worker.guard(lease) as conn:
            begin=perf_counter()
            try:
                policy_check(conn,run)
                if worker._expired(conn,lease):
                    raise DomainRejected("DEADLINE_EXPIRED")
                prove(worker,conn,lease,run)
                response=invoke(service,command,lease.token,fault)
                _,observed=prove(worker,conn,lease,run)
                if action not in observed:
                    raise DomainRejected("UNPROVEN_EFFECT")
                ack(worker,conn,lease,run,row,command,response["receipt"])
            except (InjectedFault,SQLAlchemyError) as exc:
                code=getattr(exc,"code","RECOVERY_OUTCOME_UNKNOWN")
                conn.execute(text("UPDATE recovery_actions SET state='UNKNOWN' WHERE action_id=:id"),{"id":row["action_id"]})
                conn.execute(text("UPDATE recovery_attempts SET outcome='UNKNOWN',finished_at=clock_timestamp(),latency_ms=:ms,evidence=CAST(:v AS jsonb) WHERE attempt_id=:a"),
                             {"ms":round((perf_counter()-begin)*1000),"v":json.dumps({"error_code":code}),"a":attempt})
                conn.execute(text("UPDATE step_attempts SET outcome='UNKNOWN',finished_at=clock_timestamp(),latency_ms=:ms,evidence=CAST(:v AS jsonb) WHERE attempt_id=:a"),
                             {"ms":round((perf_counter()-begin)*1000),"v":json.dumps({"error_code":code}),"a":attempt})
                _event(conn,lease.saga_id,a["service"],action,"UNKNOWN",{"run_id":str(run_id),"command_id":str(command.id)},error=code)
                pause(worker,conn,lease,run,code)
                return
            except (DomainRejected,SimulationRejected) as exc:
                code=getattr(exc,"code","PROJECTION_CONFLICT")
                conn.execute(text("UPDATE recovery_actions SET state='FAILED' WHERE action_id=:id"),{"id":row["action_id"]})
                conn.execute(text("UPDATE recovery_attempts SET outcome='FAILED',finished_at=clock_timestamp(),latency_ms=:ms,evidence=CAST(:v AS jsonb) WHERE attempt_id=:a"),
                             {"ms":round((perf_counter()-begin)*1000),"v":json.dumps({"error_code":code}),"a":attempt})
                conn.execute(text("UPDATE step_attempts SET outcome='FAILED',finished_at=clock_timestamp(),latency_ms=:ms,evidence=CAST(:v AS jsonb) WHERE attempt_id=:a"),
                             {"ms":round((perf_counter()-begin)*1000),"v":json.dumps({"error_code":code}),"a":attempt})
                finish(worker,conn,lease,run,"MANUAL_REQUIRED",code)
                return
