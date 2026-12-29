"""Collect run-level outcomes directly from durable journals and domain records."""
from collections import Counter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.coordinator import workflow_commands
from app.execution import load_run, actions_for
from app.live_verification import read_progress, terminal_result
from app.verification import verify_checkout
from app.services.commands import DomainRejected
from app.planner import SimulationRejected
from app.snapshot import json_copy


def milliseconds(end, start):
    return round(max(0,(end-start).total_seconds()*1000),3) if end is not None and start is not None else None


def measure(engines, coordinator, saga_id, case, strategy, decision):
    with engines["control"].connect() as conn:
        saga=dict(conn.execute(text("SELECT *,clock_timestamp() AS measured_at FROM sagas WHERE saga_id=:s"),{"s":saga_id}).mappings().one())
        inc=conn.execute(text("SELECT * FROM incidents WHERE saga_id=:s ORDER BY detected_at LIMIT 1"),{"s":saga_id}).mappings().one_or_none()
        onset=conn.execute(text("SELECT min(observed_at) FROM events WHERE saga_id=:s AND operation='FAULT_INJECTED'"),{"s":saga_id}).scalar_one()
        verification_event=conn.execute(text("SELECT payload FROM events WHERE saga_id=:s AND operation IN ('VERIFY_CHECKOUT','VERIFY_COMPENSATION') ORDER BY observed_at DESC LIMIT 1"),{"s":saga_id}).scalar_one_or_none()
        job=conn.execute(text("SELECT fencing_token FROM jobs WHERE saga_id=:s ORDER BY created_at DESC LIMIT 1"),{"s":saga_id}).scalar_one()
        run_id=conn.execute(text("SELECT run_id FROM recovery_runs WHERE saga_id=:s AND state='VERIFIED' ORDER BY finished_at DESC LIMIT 1"),{"s":saga_id}).scalar_one_or_none()
        run=load_run(conn,run_id) if run_id else None
        actions=actions_for(conn,run) if run else []
        steps_ok=conn.execute(text("SELECT count(*)=5 FROM saga_steps WHERE saga_id=:s AND state='SUCCEEDED'"),{"s":saga_id}).scalar_one()
        attempts=conn.execute(text("""SELECT count(DISTINCT attempt_id) FROM (
           SELECT a.attempt_id FROM step_attempts a JOIN saga_steps s USING (step_id) WHERE s.saga_id=:s
           UNION ALL SELECT a.attempt_id FROM recovery_attempts a JOIN recovery_actions r USING(action_id)
           JOIN recovery_runs run ON run.plan_id=r.plan_id WHERE run.saga_id=:s) a"""),{"s":saga_id}).scalar_one()
    frozen=saga["request_json"]
    final=saga["state"]
    duplicate=None; refunded=None; hold=None; cancelled=None; independent={"result":"UNKNOWN"}
    try:
        p={"s":saga_id}
        with engines["order"].connect() as conn:
            orders=conn.execute(text("SELECT state FROM orders WHERE saga_id=:s"),p).scalars().all()
        with engines["inventory"].connect() as conn:
            reservations=conn.execute(text("SELECT state,created_at,updated_at FROM reservations WHERE saga_id=:s"),p).mappings().all()
        with engines["payment"].connect() as conn:
            ledger=conn.execute(text("SELECT l.type,l.amount_minor FROM ledger l JOIN payments p USING(payment_id) WHERE p.saga_id=:s"),p).mappings().all()
            payments=conn.execute(text("SELECT count(*) FROM payments WHERE saga_id=:s"),p).scalar_one()
        # Count extra logical domain effects without counting journal/ledger copies twice.
        rec=Counter()
        for name in ("order","inventory","payment"):
            with engines[name].connect() as conn:
                rec.update(dict(conn.execute(text("SELECT action,count(*) FROM command_receipts WHERE saga_id=:s GROUP BY action"),p).all()))
        domain={"CREATE_ORDER":len(orders),"RESERVE_STOCK":len(reservations),
                "CAPTURE_PAYMENT":max(payments,sum(l["type"]=="CAPTURE" for l in ledger)),
                "REFUND_PAYMENT":sum(l["type"]=="REFUND" for l in ledger)}
        duplicate=sum(max(0,max(rec.get(a,0),domain.get(a,0))-1) for a in rec.keys()|domain.keys())
        refunded=sum(l["amount_minor"] for l in ledger if l["type"]=="REFUND")
        cancelled="CANCELLED" in orders
        if reservations:
            hold=sum(milliseconds(saga["measured_at"] if r["state"]=="HELD" else r["updated_at"],r["created_at"]) for r in reservations)
        else:
            hold=0.0
        if final=="COMPLETED":
            independent=verify_checkout(engines,coordinator.services,workflow_commands(saga_id,frozen),saga_id,frozen,steps_ok)
        elif final=="COMPENSATED" and run:
            journal={a["action_type"]:a["state"] for a in actions if a["action_json"]["mode"]=="DOMAIN_WRITE"}
            facts,applied=read_progress(engines,saga_id,frozen,run["snapshot_json"]["data"]["stores"],run["action_list"],journal,job)
            independent=terminal_result(facts,frozen,True,all(s=="SUCCEEDED" for s in journal.values()) and len(applied)==len(journal))
    except SQLAlchemyError:
        independent={"result":"UNKNOWN"}
    except (DomainRejected, SimulationRejected, KeyError, ValueError):
        independent={"result":"FAIL"}
    stored=verification_event.get("result") if verification_event else (run["verification"] or {}).get("result") if run else None
    # Execution stores authoritative verification in the run, not just the event.
    if run:
        stored=(run["verification"] or {}).get("result")
    verified=(final in ("COMPLETED","COMPENSATED") and independent["result"]=="PASS" and stored=="PASS"
              and duplicate==0 and (case.scenario=="H0" or (inc is not None and inc["status"]=="RESOLVED" and onset is not None)))
    cost=None
    if refunded is not None and hold is not None and cancelled is not None:
        cost=round(.5*int(cancelled or not verified)+.3*min(1,refunded/max(1,frozen["amount_minor"]))+.2*min(1,hold/60000),6)
    return {"strategy":strategy,"case_id":case.case_id,"repeat":case.repeat,"scenario":case.scenario,
            "saga_id":str(saga_id),"quantity":case.quantity,"amount_minor":frozen["amount_minor"],
            "fault_count":case.fault_count,"fault_observed":onset is not None,"incident_id":str(inc["incident_id"]) if inc else None,
            "final_state":final,"verified":verified,"verification":independent["result"],"stored_verification":stored,
            "verification_checks":independent.get("checks",{}),"risk_score":float(inc["risk_score"]) if inc and inc["risk_score"] is not None else None,
            "risk_tier":inc["risk_tier"] if inc else None,"incident_status":inc["status"] if inc else None,
            "fault_onset_at":onset.isoformat() if onset else None,"detected_at":inc["detected_at"].isoformat() if inc else None,
            "resolved_at":inc["resolved_at"].isoformat() if inc and inc["resolved_at"] else None,
            "recovery_run_id":str(run_id) if run_id else None,
            "detection_ms":milliseconds(inc["detected_at"],onset) if inc else None,
            "recovery_ms":milliseconds(inc["resolved_at"],inc["detected_at"]) if verified and inc else None,
            "checkout_ms":milliseconds(saga["updated_at"],saga["created_at"]) if verified else None,
            "duplicate_effects":duplicate,"refund_minor":refunded,"cancelled":cancelled,"stock_hold_ms":hold,"policy_cost":cost,
            "attempts":attempts,"decision_ms":round(decision["ms"],3),"decision_count":decision["count"],
            "chosen_plan":decision["plan"],"decision_errors":decision["errors"],"decision_evidence":decision.get("evidence",[]),"approval_ms":round(decision["approval_ms"],3)}
