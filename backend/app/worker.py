"""Durable, lease-fenced forward recovery worker (Phase 3).

Only an authoritative synchronized receipt read permits retrying UNKNOWN.
All compensation and adaptive plan selection are explicitly deferred.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from time import perf_counter, sleep
from uuid import UUID, uuid4, uuid5
import argparse
import json
import logging
import sys
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.config import load_settings
from app.db import make_engines, dispose_engines
from app.seed import require_demo
from app.coordinator import Coordinator, workflow_commands, _event
from app.faults import consume_fault, invoke, InjectedFault, WorkerInterrupted
from app.services.commands import DomainRejected
from app.verification import verify_checkout
from app.risk_store import persist_assessment
from app.priority import PRIORITY_ORDER_SQL

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
MAX_RECHECKS = 3


class LeaseLost(Exception):
    pass


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    saga_id: UUID
    owner: str
    token: int
    takeover: bool


def retry_delay(attempt: int) -> int:
    return min(2 ** max(0, min(attempt, 3) - 1), 4)


def classify_db_error(exc: SQLAlchemyError) -> str:
    code = getattr(getattr(exc, "orig", None), "pgcode", None)
    return {"40P01": "DB_DEADLOCK", "40001": "DB_SERIALIZATION", "57014": "DB_TIMEOUT"}.get(
        code, "DB_OUTCOME_UNKNOWN")


class Worker:
    def __init__(self, coordinator: Coordinator, owner: str | None = None, lease_seconds: int = 15):
        if not 2 <= lease_seconds <= 120:
            raise ValueError("lease_seconds must be in 2..120")
        self.coordinator = coordinator
        self.control = coordinator.control
        self.owner = owner or f"worker-{uuid4()}"
        self.lease_seconds = lease_seconds

    def claim(self, saga_id: UUID | None = None, *, scope: tuple[UUID, ...] | None = None) -> Lease | None:
        # Scope is for isolated experiment/test workers, not public API priority.
        if scope is not None and not scope:
            return None
        eligible = None if scope is None else "{" + ",".join(str(UUID(str(s))) for s in scope) + "}"
        with self.control.begin() as conn:
            row = conn.execute(text(f"""
WITH candidate AS (
 SELECT j.job_id,j.status AS old_status FROM jobs j JOIN sagas s ON s.saga_id=j.saga_id
 LEFT JOIN incidents i ON i.saga_id=s.saga_id AND i.status<>'RESOLVED'
 WHERE ((j.status='PENDING' AND j.due_at<=clock_timestamp())
     OR (j.status='RUNNING' AND j.lease_until<=clock_timestamp()))
   AND s.state IN ('RECEIVED','RUNNING','RECONCILING','WAITING','VERIFYING','RECOVERING')
   AND (CAST(:saga AS uuid) IS NULL OR j.saga_id=CAST(:saga AS uuid))
   AND (CAST(:eligible AS uuid[]) IS NULL OR j.saga_id=ANY(CAST(:eligible AS uuid[])))
 ORDER BY {PRIORITY_ORDER_SQL}
 LIMIT 1 FOR UPDATE OF j SKIP LOCKED
)
UPDATE jobs j SET status='RUNNING',lease_owner=:owner,
 lease_until=clock_timestamp()+:seconds*interval '1 second',
 fencing_token=j.fencing_token+1,updated_at=clock_timestamp()
FROM candidate c WHERE j.job_id=c.job_id
RETURNING j.job_id,j.saga_id,j.fencing_token,c.old_status
"""), {"saga": saga_id, "eligible": eligible, "owner": self.owner, "seconds": self.lease_seconds}).mappings().one_or_none()
            if row is None:
                return None
            return Lease(row["job_id"], row["saga_id"], self.owner, row["fencing_token"],
                         row["old_status"] == "RUNNING")

    @contextmanager
    def guard(self, lease: Lease):
        """Fence every control write. Hold the job row lock during a service call.

        Dispatch intent is committed in a prior transaction. The row lock prevents
        takeover while this dispatch is executing; losing the control connection
        releases it, at which point the new worker installs service-local fences
        and reconciles in-flight effects before issuing new commands.
        """
        with self.control.begin() as conn:
            row = conn.execute(text(
                "SELECT job_id FROM jobs WHERE job_id=:job AND saga_id=:saga "
                "AND status='RUNNING' AND lease_owner=:owner AND fencing_token=:token "
                "AND lease_until>clock_timestamp() FOR UPDATE"
            ), {"job": lease.job_id, "saga": lease.saga_id, "owner": lease.owner,
                "token": lease.token}).scalar_one_or_none()
            if row is None:
                raise LeaseLost()
            self._renew(conn, lease)
            yield conn
            self._renew(conn, lease)

    def _renew(self, conn, lease):
        conn.execute(text(
            "UPDATE jobs SET lease_until=clock_timestamp()+:seconds*interval '1 second',updated_at=clock_timestamp() "
            "WHERE job_id=:job AND status='RUNNING' AND lease_owner=:owner AND fencing_token=:token"
        ), {"seconds": self.lease_seconds, "job": lease.job_id, "owner": lease.owner, "token": lease.token})

    def _state(self, conn, lease, state):
        conn.execute(text(
            "UPDATE sagas SET state=:state,version=version+1,updated_at=clock_timestamp() "
            "WHERE saga_id=:saga AND state NOT IN ('COMPLETED','COMPENSATED')"
        ), {"saga": lease.saga_id, "state": state})
        # Lock incident rows before plans, matching simulation persistence.
        conn.execute(text("SELECT incident_id FROM incidents WHERE saga_id=:saga ORDER BY incident_id FOR UPDATE"), {"saga": lease.saga_id})
        # Advisory plans never authorize this worker. Any workflow transition
        # makes the earlier snapshot stale and requires a fresh simulation.
        conn.execute(text(
            "UPDATE recovery_plans SET status='STALE' WHERE status IN ('SELECTED','ELIGIBLE') "
            "AND incident_id IN (SELECT incident_id FROM incidents WHERE saga_id=:saga)"
        ), {"saga": lease.saga_id})

    def _expired(self, conn, lease):
        return conn.execute(text(
            "SELECT deadline<=clock_timestamp() FROM sagas WHERE saga_id=:saga"
        ), {"saga": lease.saga_id}).scalar_one()

    def _incident(self, conn, lease, step, code, status):
        current = conn.execute(text(
            "SELECT incident_id FROM incidents WHERE saga_id=:saga AND status<>'RESOLVED'"
        ), {"saga": lease.saga_id}).scalar_one_or_none()
        if current is None:
            current = uuid4()
            conn.execute(text(
                "INSERT INTO incidents (incident_id,saga_id,error_type,status,failed_step) "
                "VALUES (:id,:saga,:code,:status,:step)"
            ), {"id": current, "saga": lease.saga_id, "code": code, "status": status, "step": step})
        else:
            conn.execute(text(
                "UPDATE incidents SET status=:status,error_type=:code,failed_step=:step WHERE incident_id=:id"
            ), {"id": current, "status": status, "code": code, "step": step})
        assessment = persist_assessment(conn, current, lease.saga_id, step, code)
        _event(conn, lease.saga_id, "control", "INCIDENT", status,
               {"incident_id": str(current), "failed_step": step, "error_type": code, "fencing_token": lease.token,
                "risk_score": assessment["risk_score"], "risk_tier": assessment["risk_tier"],
                "policy_version": assessment["policy_version"], "assessment_id": assessment["assessment_id"]},
               error=code)

    def _release(self, conn, lease, status, delay=0):
        conn.execute(text(
            "UPDATE jobs SET status=:status,lease_owner=NULL,lease_until=NULL,"
            "due_at=clock_timestamp()+:delay*interval '1 second',updated_at=clock_timestamp() "
            "WHERE job_id=:job AND lease_owner=:owner AND fencing_token=:token AND status='RUNNING'"
        ), {"status": status, "delay": delay, "job": lease.job_id, "owner": lease.owner, "token": lease.token})

    def _manual(self, conn, lease, step, code):
        self._incident(conn, lease, step, code, "MANUAL_REQUIRED")
        self._state(conn, lease, "MANUAL_REQUIRED")
        self._release(conn, lease, "FAILED")

    def _wait(self, conn, lease, step, code, attempt=1, recheck=False):
        if recheck:
            rechecks = conn.execute(text(
                "UPDATE jobs SET rechecks=rechecks+1 WHERE job_id=:job RETURNING rechecks"
            ), {"job": lease.job_id}).scalar_one()
            attempt = rechecks
            if rechecks > MAX_RECHECKS:
                self._manual(conn, lease, step, "RECHECK_LIMIT_EXHAUSTED")
                return
        if self._expired(conn, lease):
            self._manual(conn, lease, step, "DEADLINE_EXPIRED")
            return
        self._incident(conn, lease, step, code, "WAITING")
        self._state(conn, lease, "WAITING")
        delay = retry_delay(attempt)
        _event(conn, lease.saga_id, "control", "WAIT_AND_RECHECK", "SCHEDULED",
               {"delay_seconds": delay, "reason": code, "step": step})
        self._release(conn, lease, "PENDING", delay)

    def _step(self, conn, lease, action):
        return conn.execute(text(
            "SELECT step_id,state,attempt_count FROM saga_steps WHERE saga_id=:saga AND step_name=:step"
        ), {"saga": lease.saga_id, "step": action}).mappings().one()

    def _close_interrupted_attempt(self, conn, step_id):
        conn.execute(text(
            "UPDATE step_attempts SET outcome='UNKNOWN',finished_at=clock_timestamp(),"
            "latency_ms=GREATEST(0,CAST(EXTRACT(EPOCH FROM (clock_timestamp()-started_at))*1000 AS INTEGER)),"
            "evidence=CAST(:evidence AS jsonb) WHERE step_id=:step AND finished_at IS NULL"
        ), {"step": step_id, "evidence": json.dumps({"error_code": "WORKER_INTERRUPTED"})})

    def process_one(self, saga_id: UUID | None = None) -> bool:
        lease = self.claim(saga_id)
        if lease is None:
            return False
        try:
            self._process(lease)
        except LeaseLost:
            logger.warning("Lease lost for saga %s; stop stale worker.", lease.saga_id)
        except WorkerInterrupted:
            # Process entrypoint exits. The control guard transaction rolled back;
            # durable dispatch intent and service receipt remain for the next worker.
            raise
        except SQLAlchemyError:
            logger.warning("Control operation interrupted for saga %s; lease will expire.", lease.saga_id)
        except Exception as exc:
            logger.error("Unexpected worker failure (%s) for saga %s; lease will expire.",
                         type(exc).__name__, lease.saga_id)
        return True

    def _process(self, lease: Lease):
        saga = lease.saga_id
        with self.guard(lease) as conn:
            run_id = conn.execute(text("SELECT recovery_run_id FROM jobs WHERE job_id=:id"), {"id": lease.job_id}).scalar_one()
        if run_id is not None:
            from app.execution import process_recovery
            process_recovery(self, lease, run_id)
            return
        with self.guard(lease) as conn:
            row = conn.execute(text("SELECT state,request_json FROM sagas WHERE saga_id=:saga"),
                               {"saga": saga}).mappings().one()
            frozen = row["request_json"]
            commands = workflow_commands(saga, frozen)
            active_steps = [command.action for _, command in commands
                            if self._step(conn, lease, command.action)["state"] != "SUCCEEDED"]
            pending = active_steps[0] if active_steps else "VERIFY_CHECKOUT"
            if self._expired(conn, lease):
                self._manual(conn, lease, pending, "DEADLINE_EXPIRED")
                return
            if lease.takeover:
                self._incident(conn, lease, pending, "WORKER_LEASE_EXPIRED", "OPEN")
            self._state(conn, lease, "RUNNING" if row["state"] == "RECEIVED" else "RECONCILING")
            _event(conn, saga, "control", "JOB_CLAIMED", "SUCCEEDED",
                   {"job_id": str(lease.job_id), "fencing_token": lease.token,
                    "takeover": lease.takeover, "owner": lease.owner})
            # Fencing all stores precedes any new dispatch after takeover.
            try:
                for service in self.coordinator.services.values():
                    service.advance_fence(saga, lease.token)
            except SQLAlchemyError as exc:
                self._wait(conn, lease, pending, classify_db_error(exc), recheck=True)
                return
            except DomainRejected as exc:
                self._manual(conn, lease, pending, exc.code)
                return
        for service_name, command in commands:
            service = self.coordinator.services[service_name]
            action = command.action
            fault = None
            with self.guard(lease) as conn:
                step = self._step(conn, lease, action)
                if step["state"] == "SUCCEEDED":
                    continue
                if self._expired(conn, lease):
                    self._manual(conn, lease, action, "DEADLINE_EXPIRED")
                    return
                if step["state"] in ("DISPATCHED", "UNKNOWN"):
                    self._state(conn, lease, "RECONCILING")
                    self._close_interrupted_attempt(conn, step["step_id"])
                    try:
                        receipt = service.reconcile_receipt(command, lease.token)
                    except SQLAlchemyError as exc:
                        self._wait(conn, lease, action, classify_db_error(exc), recheck=True)
                        return
                    except DomainRejected as exc:
                        self._manual(conn, lease, action, exc.code)
                        return
                    if receipt is not None:
                        conn.execute(text(
                            "UPDATE saga_steps SET state='SUCCEEDED',last_error=NULL,updated_at=clock_timestamp() WHERE step_id=:id"
                        ), {"id": step["step_id"]})
                        _event(conn, saga, service_name, action, "SUCCEEDED",
                               {"status": "RECONCILED_APPLIED", "receipt": receipt},
                               event_id=UUID(receipt["event_id"]))
                        _event(conn, saga, "control", "RECONCILED_APPLIED", "SUCCEEDED",
                               {"step": action, "command_id": str(command.id)})
                        conn.execute(text("UPDATE jobs SET rechecks=0 WHERE job_id=:job"), {"job": lease.job_id})
                        continue
                    _event(conn, saga, "control", "RECONCILED_NOT_APPLIED", "SUCCEEDED",
                           {"step": action, "command_id": str(command.id)})
                    # The synchronized receipt lookup proved non-application.
                    conn.execute(text(
                        "UPDATE saga_steps SET state='PENDING',updated_at=clock_timestamp() WHERE step_id=:id"
                    ), {"id": step["step_id"]})
                elif step["state"] != "PENDING":
                    self._manual(conn, lease, action, "NON_RETRYABLE_STEP")
                    return
                if step["attempt_count"] >= MAX_ATTEMPTS:
                    self._manual(conn, lease, action, "RETRY_LIMIT_EXHAUSTED")
                    return
                self._state(conn, lease, "RUNNING")
                attempt_id = uuid4()
                attempt_no = step["attempt_count"] + 1
                conn.execute(text(
                    "UPDATE saga_steps SET state='DISPATCHED',attempt_count=attempt_count+1,"
                    "updated_at=clock_timestamp() WHERE step_id=:id AND state='PENDING'"
                ), {"id": step["step_id"]})
                conn.execute(text("INSERT INTO step_attempts (attempt_id,step_id) VALUES (:attempt,:step)"),
                             {"attempt": attempt_id, "step": step["step_id"]})
                fault = consume_fault(conn, saga, action)
                if fault:
                    _event(conn, saga, service_name, "FAULT_INJECTED", "INJECTED",
                           {**fault, "step": action, "attempt": attempt_no})
                _event(conn, saga, service_name, action, "DISPATCHED",
                       {"command_id": str(command.id), "attempt_id": str(attempt_id),
                        "fencing_token": lease.token})
            # Intent is committed. Acquire a fresh control fence before remote call.
            with self.guard(lease) as conn:
                start = perf_counter()
                status, code, envelope = "SUCCEEDED", None, None
                try:
                    envelope = invoke(service, command, lease.token, fault)
                except InjectedFault as exc:
                    status, code = "UNKNOWN", exc.code
                except DomainRejected as exc:
                    status, code = "FAILED", exc.code
                except SQLAlchemyError as exc:
                    status, code = "UNKNOWN", classify_db_error(exc)
                elapsed = round((perf_counter() - start) * 1000)
                evidence = envelope or {"error_code": code}
                conn.execute(text(
                    "UPDATE step_attempts SET outcome=:status,finished_at=clock_timestamp(),latency_ms=:latency,"
                    "evidence=CAST(:evidence AS jsonb) WHERE attempt_id=:id AND finished_at IS NULL"
                ), {"status": status, "latency": elapsed, "evidence": json.dumps(evidence), "id": attempt_id})
                conn.execute(text(
                    "UPDATE saga_steps SET state=:status,last_error=:code,updated_at=clock_timestamp() "
                    "WHERE step_id=:id AND state='DISPATCHED'"
                ), {"status": status, "code": code, "id": step["step_id"]})
                event_id = UUID(envelope["receipt"]["event_id"]) if envelope else None
                _event(conn, saga, service_name, command.action, status, evidence, elapsed, code, event_id)
                if status == "UNKNOWN":
                    self._wait(conn, lease, action, code, attempt_no)
                    return
                if status == "FAILED":
                    self._manual(conn, lease, action, code)
                    return
                conn.execute(text("UPDATE jobs SET rechecks=0 WHERE job_id=:job"), {"job": lease.job_id})
        with self.guard(lease) as conn:
            succeeded = conn.execute(text(
                "SELECT count(*) FROM saga_steps WHERE saga_id=:saga AND state='SUCCEEDED'"
            ), {"saga": saga}).scalar_one()
            self._state(conn, lease, "VERIFYING")
            # The locked job and service fences prevent a competing normal worker.
            result = verify_checkout(self.coordinator.engines, self.coordinator.services,
                                     commands, saga, frozen, succeeded == len(commands))
            _event(conn, saga, "control", "VERIFY_CHECKOUT", result["result"], result)
            if result["result"] == "PASS":
                self._state(conn, lease, "COMPLETED")
                conn.execute(text(
                    "UPDATE incidents SET status='RESOLVED',resolved_at=clock_timestamp() "
                    "WHERE saga_id=:saga AND status<>'RESOLVED'"
                ), {"saga": saga})
                self._release(conn, lease, "DONE")
            elif result["result"] == "FAIL":
                self._manual(conn, lease, "VERIFY_CHECKOUT", "SEMANTIC_MISMATCH")
            else:
                self._wait(conn, lease, "VERIFY_CHECKOUT", "AUTHORITATIVE_READ_UNAVAILABLE", recheck=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Claim at most one due job.")
    parser.add_argument("--saga-id", type=UUID, help="Restrict processing to one saga.")
    parser.add_argument("--lease-seconds", type=int, default=15)
    parser.add_argument("--poll-interval", type=float, default=0.5)
    args = parser.parse_args()
    if not 0.1 <= args.poll_interval <= 10:
        parser.error("poll interval must be in 0.1..10 seconds")
    settings = load_settings()
    require_demo(settings)
    engines = make_engines(settings)
    worker = Worker(Coordinator(engines), lease_seconds=args.lease_seconds)
    print(f"DataAfterlife durable worker: {worker.owner}", flush=True)
    try:
        while True:
            try:
                worked = worker.process_one(args.saga_id)
            except SQLAlchemyError:
                logger.warning("Control DB unavailable; waiting for connectivity.")
                worked = False
                if args.once:
                    return 1
            if args.once:
                return 0
            if not worked:
                sleep(args.poll_interval)
    except WorkerInterrupted:
        print("Controlled interruption after service commit. Restart worker to reconcile.", flush=True)
        return 75
    except KeyboardInterrupt:
        return 0
    finally:
        dispose_engines(engines)


if __name__ == "__main__":
    sys.exit(main())
