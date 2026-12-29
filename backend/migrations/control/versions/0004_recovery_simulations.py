"""Persist read-only simulation runs and advisory candidate explanations."""
from alembic import op

revision = "control_0004"
down_revision = "control_0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE recovery_simulations (
 simulation_id UUID PRIMARY KEY, incident_id UUID NOT NULL REFERENCES incidents(incident_id),
 snapshot_hash TEXT NOT NULL, snapshot_json JSONB NOT NULL,
 snapshot_stable BOOLEAN NOT NULL, policy_version TEXT NOT NULL REFERENCES policies(policy_version),
 recommended_plan_id UUID, recommendation_reason TEXT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("ALTER TABLE recovery_plans ADD COLUMN simulation_id UUID REFERENCES recovery_simulations(simulation_id)")
    op.execute("ALTER TABLE recovery_plans ADD COLUMN simulation_result JSONB NOT NULL DEFAULT '{}'")
    op.execute("ALTER TABLE recovery_plans ADD COLUMN components JSONB NOT NULL DEFAULT '{}'")
    op.execute("CREATE INDEX ix_simulations_incident_time ON recovery_simulations (incident_id,created_at DESC)")
    op.execute("CREATE INDEX ix_plans_simulation ON recovery_plans (simulation_id)")


def downgrade():
    op.drop_column("recovery_plans", "components")
    op.drop_column("recovery_plans", "simulation_result")
    op.drop_column("recovery_plans", "simulation_id")
    op.drop_table("recovery_simulations")
