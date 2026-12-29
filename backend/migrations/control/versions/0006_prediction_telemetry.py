"""Persist actual telemetry probes and advisory predictions (nullable fallback score)."""
from alembic import op
revision = "control_0006"
down_revision = "control_0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE telemetry_probes (
 probe_id UUID PRIMARY KEY, service TEXT NOT NULL CHECK (service IN ('order','inventory','payment')),
 sample_bucket TIMESTAMPTZ NOT NULL, observed_at TIMESTAMPTZ NOT NULL,
 ready BOOLEAN NOT NULL, status TEXT NOT NULL, latency_ms DOUBLE PRECISION CHECK(latency_ms>=0),
 queue_depth INTEGER CHECK(queue_depth>=0), active_saga_count INTEGER CHECK(active_saga_count>=0),
 UNIQUE(service,sample_bucket)
)""")
    op.execute("CREATE INDEX ix_telemetry_probes_window ON telemetry_probes(service,observed_at)")
    op.execute("ALTER TABLE predictions ALTER COLUMN probability DROP NOT NULL")
    op.execute("ALTER TABLE predictions ADD COLUMN threshold NUMERIC CHECK(threshold BETWEEN 0 AND 1)")
    op.execute("ALTER TABLE predictions ADD COLUMN mode TEXT NOT NULL DEFAULT 'MODEL' CHECK(mode IN ('MODEL','DETERMINISTIC'))")
    op.execute("ALTER TABLE predictions ADD COLUMN warning BOOLEAN NOT NULL DEFAULT FALSE")
    op.execute("ALTER TABLE predictions ADD COLUMN observed_warning BOOLEAN NOT NULL DEFAULT FALSE")
    op.execute("ALTER TABLE predictions ADD COLUMN reason TEXT NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE predictions ADD COLUMN data_quality JSONB NOT NULL DEFAULT '{}'")
    op.execute("ALTER TABLE predictions ADD COLUMN sample_bucket TIMESTAMPTZ")
    op.execute("ALTER TABLE predictions ADD CONSTRAINT ck_prediction_mode_probability CHECK "
               "((mode='MODEL' AND probability IS NOT NULL) OR (mode='DETERMINISTIC' AND probability IS NULL))")
    op.execute("CREATE UNIQUE INDEX uq_prediction_bucket ON predictions(service,sample_bucket)")
    op.execute("CREATE INDEX ix_predictions_window ON predictions(service,window_end DESC)")
    op.execute("CREATE INDEX ix_step_attempt_window ON step_attempts(finished_at)")
    op.execute("CREATE INDEX ix_recovery_attempt_window ON recovery_attempts(finished_at)")
    op.execute("CREATE INDEX ix_step_attempt_order ON step_attempts(step_id,started_at)")
    op.execute("CREATE INDEX ix_recovery_attempt_order ON recovery_attempts(action_id,started_at)")


def downgrade():
    # Refuse downgrade if fallback rows exist; never invent a probability.
    for name in ("ix_recovery_attempt_order","ix_step_attempt_order","ix_recovery_attempt_window","ix_step_attempt_window","ix_predictions_window","uq_prediction_bucket"):
        op.execute(f"DROP INDEX {name}")
    op.execute("ALTER TABLE predictions DROP CONSTRAINT ck_prediction_mode_probability")
    op.execute("ALTER TABLE predictions ALTER COLUMN probability SET NOT NULL")
    for name in ("sample_bucket","data_quality","reason","observed_warning","warning","mode","threshold"):
        op.drop_column("predictions",name)
    op.drop_table("telemetry_probes")
