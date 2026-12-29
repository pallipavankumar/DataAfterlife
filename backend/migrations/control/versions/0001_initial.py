"""Initial immutable migration for the control store."""
from alembic import op

revision = "control_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE policies (
 policy_version TEXT PRIMARY KEY, settings JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE demo_actors (
 actor_id TEXT PRIMARY KEY, role TEXT NOT NULL CHECK (role IN ('customer','operator','admin')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE sagas (
 saga_id UUID PRIMARY KEY, order_id UUID NOT NULL UNIQUE, idempotency_key TEXT NOT NULL UNIQUE,
 request_hash TEXT NOT NULL, request_json JSONB NOT NULL,
 state TEXT NOT NULL CHECK (state IN ('RECEIVED','RUNNING','FAILED','RECONCILING','PLANNING','RECOVERING',
 'VERIFYING','WAITING','MANUAL_REQUIRED','COMPLETED','COMPENSATED')),
 version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
 deadline TIMESTAMPTZ NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE saga_steps (
 step_id UUID PRIMARY KEY, saga_id UUID NOT NULL REFERENCES sagas(saga_id),
 step_name TEXT NOT NULL, command_id UUID NOT NULL UNIQUE,
 state TEXT NOT NULL CHECK (state IN ('PENDING','DISPATCHED','SUCCEEDED','FAILED','UNKNOWN','COMPENSATED')),
 attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0), last_error TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE (saga_id, step_name)
)""")
    op.execute("""CREATE TABLE step_attempts (
 attempt_id UUID PRIMARY KEY, step_id UUID NOT NULL REFERENCES saga_steps(step_id),
 started_at TIMESTAMPTZ NOT NULL DEFAULT now(), finished_at TIMESTAMPTZ,
 outcome TEXT CHECK (outcome IN ('SUCCEEDED','FAILED','UNKNOWN')),
 latency_ms INTEGER CHECK (latency_ms >= 0), evidence JSONB NOT NULL DEFAULT '{}'
)""")
    op.execute("""CREATE TABLE incidents (
 incident_id UUID PRIMARY KEY, saga_id UUID NOT NULL REFERENCES sagas(saga_id),
 error_type TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('OPEN','WAITING','MANUAL_REQUIRED','RESOLVED')),
 failed_step TEXT NOT NULL, detected_at TIMESTAMPTZ NOT NULL DEFAULT now(), resolved_at TIMESTAMPTZ,
 risk_score NUMERIC CHECK (risk_score BETWEEN 0 AND 100), risk_factors JSONB NOT NULL DEFAULT '{}'
)""")
    op.execute("""CREATE UNIQUE INDEX uq_active_incident ON incidents (saga_id) WHERE status <> 'RESOLVED'""")
    op.execute("""CREATE TABLE recovery_plans (
 plan_id UUID PRIMARY KEY, incident_id UUID NOT NULL REFERENCES incidents(incident_id),
 plan_type TEXT NOT NULL, action_list JSONB NOT NULL, snapshot_hash TEXT NOT NULL,
 score NUMERIC CHECK (score BETWEEN 0 AND 1),
 status TEXT NOT NULL CHECK (status IN ('ELIGIBLE','REJECTED','SELECTED','EXECUTED','STALE')),
 reason JSONB NOT NULL DEFAULT '{}', policy_version TEXT NOT NULL REFERENCES policies(policy_version),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE UNIQUE INDEX uq_active_plan ON recovery_plans (incident_id) WHERE status = 'SELECTED'""")
    op.execute("""CREATE TABLE recovery_actions (
 action_id UUID PRIMARY KEY, plan_id UUID NOT NULL REFERENCES recovery_plans(plan_id),
 command_id UUID NOT NULL UNIQUE, action_type TEXT NOT NULL, target_service TEXT NOT NULL,
 state TEXT NOT NULL CHECK (state IN ('PENDING','DISPATCHED','SUCCEEDED','FAILED','UNKNOWN','COMPENSATED')),
 attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0), result_json JSONB,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE jobs (
 job_id UUID PRIMARY KEY, saga_id UUID NOT NULL REFERENCES sagas(saga_id),
 due_at TIMESTAMPTZ NOT NULL DEFAULT now(), status TEXT NOT NULL CHECK (status IN ('PENDING','RUNNING','DONE','FAILED')),
 lease_owner TEXT, lease_until TIMESTAMPTZ, fencing_token BIGINT NOT NULL DEFAULT 0 CHECK (fencing_token >= 0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE UNIQUE INDEX uq_active_job ON jobs (saga_id) WHERE status IN ('PENDING','RUNNING')""")
    op.execute("""CREATE INDEX ix_jobs_due ON jobs (status, due_at)""")
    op.execute("""CREATE TABLE events (
 event_id UUID PRIMARY KEY, saga_id UUID REFERENCES sagas(saga_id),
 service TEXT NOT NULL, operation TEXT NOT NULL, observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 latency_ms INTEGER CHECK (latency_ms >= 0), outcome TEXT NOT NULL, error_code TEXT,
 payload JSONB NOT NULL DEFAULT '{}'
)""")
    op.execute("""CREATE INDEX ix_events_service_time ON events (service, observed_at)""")
    op.execute("""CREATE INDEX ix_events_saga_time ON events (saga_id, observed_at)""")
    op.execute("""CREATE TABLE predictions (
 prediction_id UUID PRIMARY KEY, service TEXT NOT NULL, window_end TIMESTAMPTZ NOT NULL,
 horizon_s INTEGER NOT NULL CHECK (horizon_s > 0), probability NUMERIC NOT NULL CHECK (probability BETWEEN 0 AND 1),
 model_version TEXT NOT NULL, feature_json JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE audit_log (
 audit_id UUID PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, subject_id TEXT NOT NULL,
 before_after JSONB NOT NULL DEFAULT '{}', timestamp TIMESTAMPTZ NOT NULL DEFAULT now(),
 policy_version TEXT REFERENCES policies(policy_version), result TEXT NOT NULL DEFAULT 'OK'
)""")
    op.execute("""CREATE INDEX ix_audit_subject ON audit_log (subject_id, timestamp)""")
    op.execute("""CREATE TABLE experiment_runs (
 run_id UUID PRIMARY KEY, seed BIGINT NOT NULL, configuration JSONB NOT NULL,
 strategy TEXT NOT NULL, started_at TIMESTAMPTZ NOT NULL DEFAULT now(), finished_at TIMESTAMPTZ,
 dataset_hash TEXT
)""")
    op.execute("""CREATE TABLE experiment_results (
 run_id UUID PRIMARY KEY REFERENCES experiment_runs(run_id), metrics JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")


def downgrade():
    op.drop_table("experiment_results")
    op.drop_table("experiment_runs")
    op.drop_table("audit_log")
    op.drop_table("predictions")
    op.drop_table("events")
    op.drop_table("jobs")
    op.drop_table("recovery_actions")
    op.drop_table("recovery_plans")
    op.drop_table("incidents")
    op.drop_table("step_attempts")
    op.drop_table("saga_steps")
    op.drop_table("sagas")
    op.drop_table("demo_actors")
    op.drop_table("policies")

