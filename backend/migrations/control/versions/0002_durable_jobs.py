"""Durable fault lab and bounded job rechecks."""
from alembic import op

revision = "control_0002"
down_revision = "control_0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE jobs ADD COLUMN rechecks INTEGER NOT NULL DEFAULT 0 CHECK (rechecks >= 0)")
    op.execute("ALTER TABLE jobs ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now()")
    op.execute("""CREATE TABLE faults (
 fault_id UUID PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, saga_id UUID REFERENCES sagas(saga_id),
 scenario TEXT NOT NULL CHECK (scenario IN ('F1','F2','F3','F4','F5','F7')),
 step_name TEXT NOT NULL, mode TEXT NOT NULL CHECK (mode IN ('TIMEOUT_BEFORE','LOST_ACK','UNAVAILABLE','DEADLOCK','CRASH_AFTER_COMMIT')),
 remaining INTEGER NOT NULL CHECK (remaining BETWEEN 0 AND 3),
 created_by TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), expires_at TIMESTAMPTZ NOT NULL
)""")
    op.execute("CREATE INDEX ix_faults_saga ON faults (saga_id,step_name)")
    # Preserve and enqueue nonterminal intents accepted by Phase 2.
    op.execute("""INSERT INTO jobs (job_id,saga_id,status)
 SELECT gen_random_uuid(),saga_id,'PENDING' FROM sagas s
 WHERE s.state IN ('RECEIVED','RUNNING','VERIFYING','WAITING','RECONCILING')
 AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.saga_id=s.saga_id)""")


def downgrade():
    op.drop_table("faults")
    op.drop_column("jobs", "updated_at")
    op.drop_column("jobs", "rechecks")
