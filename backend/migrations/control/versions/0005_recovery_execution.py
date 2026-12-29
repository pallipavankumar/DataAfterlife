"""Durable, approved recovery runs, bound to an existing fenced job."""
from alembic import op

revision = "control_0005"
down_revision = "control_0004"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE faults DROP CONSTRAINT faults_scenario_check")
    op.execute("ALTER TABLE faults ADD CONSTRAINT faults_scenario_check CHECK (scenario IN ('F1','F2','F3','F4','F5','F6','F7','F8'))")
    op.execute("ALTER TABLE faults DROP CONSTRAINT faults_mode_check")
    op.execute("ALTER TABLE faults ADD CONSTRAINT faults_mode_check CHECK (mode IN ('TIMEOUT_BEFORE','LOST_ACK','UNAVAILABLE','DEADLOCK','CRASH_AFTER_COMMIT','PERMANENT_REJECTION'))")
    op.execute("ALTER TABLE faults ADD COLUMN recovery_crash_pending BOOLEAN NOT NULL DEFAULT FALSE")
    op.execute("""CREATE TABLE recovery_runs (
 run_id UUID PRIMARY KEY, plan_id UUID NOT NULL UNIQUE REFERENCES recovery_plans(plan_id),
 saga_id UUID NOT NULL REFERENCES sagas(saga_id), incident_id UUID NOT NULL REFERENCES incidents(incident_id),
 job_id UUID NOT NULL REFERENCES jobs(job_id),
 state TEXT NOT NULL CHECK (state IN ('QUEUED','RUNNING','WAITING','VERIFIED','MANUAL_REQUIRED','STALE','DEFERRED')),
 approved_by TEXT NOT NULL, policy_version TEXT NOT NULL REFERENCES policies(policy_version),
 snapshot_hash TEXT NOT NULL, error_code TEXT, verification JSONB,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), started_at TIMESTAMPTZ, finished_at TIMESTAMPTZ
)""")
    op.execute("CREATE UNIQUE INDEX uq_active_recovery_run ON recovery_runs(saga_id) WHERE state IN ('QUEUED','RUNNING','WAITING')")
    op.execute("ALTER TABLE jobs ADD COLUMN recovery_run_id UUID REFERENCES recovery_runs(run_id)")
    op.execute("ALTER TABLE recovery_actions ADD COLUMN ordinal INTEGER")
    op.execute("ALTER TABLE recovery_actions ADD COLUMN action_json JSONB NOT NULL DEFAULT '{}'")
    op.execute("CREATE UNIQUE INDEX ix_plan_action_ordinal ON recovery_actions(plan_id,ordinal)")
    op.execute("""CREATE TABLE recovery_attempts (
 attempt_id UUID PRIMARY KEY, action_id UUID NOT NULL REFERENCES recovery_actions(action_id),
 started_at TIMESTAMPTZ NOT NULL DEFAULT now(), finished_at TIMESTAMPTZ,
 outcome TEXT CHECK (outcome IN ('SUCCEEDED','FAILED','UNKNOWN')),
 latency_ms INTEGER CHECK (latency_ms >= 0), evidence JSONB NOT NULL DEFAULT '{}'
)""")


def downgrade():
    op.drop_table("recovery_attempts")
    op.execute("DROP INDEX ix_plan_action_ordinal")
    op.drop_column("recovery_actions", "action_json")
    op.drop_column("recovery_actions", "ordinal")
    op.drop_column("jobs", "recovery_run_id")
    op.drop_table("recovery_runs")
    op.drop_column("faults", "recovery_crash_pending")
    op.execute("ALTER TABLE faults DROP CONSTRAINT faults_scenario_check")
    op.execute("ALTER TABLE faults ADD CONSTRAINT faults_scenario_check CHECK (scenario IN ('F1','F2','F3','F4','F5','F7'))")
    op.execute("ALTER TABLE faults DROP CONSTRAINT faults_mode_check")
    op.execute("ALTER TABLE faults ADD CONSTRAINT faults_mode_check CHECK (mode IN ('TIMEOUT_BEFORE','LOST_ACK','UNAVAILABLE','DEADLOCK','CRASH_AFTER_COMMIT'))")
