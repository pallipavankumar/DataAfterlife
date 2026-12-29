"""Versioned risk policy, current incident analysis and append-only assessment history."""
from alembic import op

revision = "control_0003"
down_revision = "control_0002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE active_policy (
 singleton INTEGER PRIMARY KEY CHECK (singleton=1),
 policy_version TEXT NOT NULL REFERENCES policies(policy_version),
 activated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""INSERT INTO active_policy (singleton,policy_version)
 SELECT 1,policy_version FROM policies WHERE policy_version='v1'""")
    op.execute("ALTER TABLE incidents ADD COLUMN risk_tier TEXT CHECK (risk_tier IN ('LOW','MEDIUM','HIGH'))")
    op.execute("ALTER TABLE incidents ADD COLUMN risk_policy_version TEXT REFERENCES policies(policy_version)")
    op.execute("ALTER TABLE incidents ADD COLUMN dependency_analysis JSONB NOT NULL DEFAULT '{}'")
    op.execute("ALTER TABLE incidents ADD COLUMN assessed_at TIMESTAMPTZ")
    op.execute("""CREATE TABLE incident_assessments (
 assessment_id UUID PRIMARY KEY, incident_id UUID NOT NULL REFERENCES incidents(incident_id) ON DELETE CASCADE,
 policy_version TEXT NOT NULL REFERENCES policies(policy_version),
 risk_score NUMERIC(5,2) NOT NULL CHECK (risk_score BETWEEN 0 AND 100),
 risk_tier TEXT NOT NULL CHECK (
   (risk_tier='LOW' AND risk_score<40) OR (risk_tier='MEDIUM' AND risk_score>=40 AND risk_score<70)
   OR (risk_tier='HIGH' AND risk_score>=70)
 ),
 risk_factors JSONB NOT NULL, dependency_analysis JSONB NOT NULL,
 assessed_at TIMESTAMPTZ NOT NULL
)""")
    op.execute("CREATE INDEX ix_assessments_incident_time ON incident_assessments (incident_id,assessed_at)")
    op.execute("CREATE INDEX ix_incident_priority ON incidents (risk_score DESC,detected_at) WHERE status<>'RESOLVED'")


def downgrade():
    op.drop_index("ix_incident_priority", table_name="incidents")
    op.drop_table("incident_assessments")
    op.drop_column("incidents", "assessed_at")
    op.drop_column("incidents", "dependency_analysis")
    op.drop_column("incidents", "risk_policy_version")
    op.drop_column("incidents", "risk_tier")
    op.drop_table("active_policy")
