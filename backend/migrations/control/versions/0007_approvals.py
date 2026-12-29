"""Bind recovery requests and signed-in decisions to a simulation plan."""
from alembic import op

revision = "control_0007"
down_revision = "control_0006"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE recovery_requests (
 request_id UUID PRIMARY KEY,
 incident_id UUID NOT NULL REFERENCES incidents(incident_id) ON DELETE CASCADE,
 plan_id UUID NOT NULL UNIQUE REFERENCES recovery_plans(plan_id) ON DELETE CASCADE,
 snapshot_hash TEXT NOT NULL, amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
 required_votes INTEGER NOT NULL CHECK (required_votes IN (1,2)),
 requested_by TEXT NOT NULL, reason TEXT NOT NULL,
 status TEXT NOT NULL CHECK (status IN ('PENDING','QUEUED','REJECTED','STALE')),
 decisions JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(decisions)='array'),
 run_id UUID UNIQUE REFERENCES recovery_runs(run_id) ON DELETE SET NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
)""")
    op.execute("""CREATE UNIQUE INDEX uq_pending_request ON recovery_requests (incident_id)
                  WHERE status='PENDING'""")
    op.execute("CREATE INDEX ix_request_time ON recovery_requests (created_at DESC)")
    op.execute("ALTER TABLE demo_actors DROP CONSTRAINT demo_actors_role_check")
    op.execute("""ALTER TABLE demo_actors ADD CONSTRAINT demo_actors_role_check
                  CHECK (role IN ('customer','operator','admin','auditor'))""")


def downgrade():
    op.drop_table("recovery_requests")
    op.execute("DELETE FROM demo_actors WHERE actor_id='demo-auditor' AND role='auditor'")
    op.execute("ALTER TABLE demo_actors DROP CONSTRAINT demo_actors_role_check")
    op.execute("""ALTER TABLE demo_actors ADD CONSTRAINT demo_actors_role_check
                  CHECK (role IN ('customer','operator','admin'))""")
