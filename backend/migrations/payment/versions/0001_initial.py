"""Initial immutable migration for the payment store."""
from alembic import op

revision = "payment_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE payments (
 payment_id UUID PRIMARY KEY, saga_id UUID NOT NULL UNIQUE,
 amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
 state TEXT NOT NULL CHECK (state IN ('CAPTURED','REFUNDED')),
 version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE ledger (
 entry_id UUID PRIMARY KEY, payment_id UUID NOT NULL REFERENCES payments(payment_id),
 command_id UUID NOT NULL UNIQUE, type TEXT NOT NULL CHECK (type IN ('CAPTURE','REFUND')),
 amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0), created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE (payment_id, type)
)""")
    op.execute("""CREATE TABLE command_receipts (
 command_id UUID PRIMARY KEY, saga_id UUID NOT NULL, action TEXT NOT NULL,
 request_hash TEXT NOT NULL, result_json JSONB NOT NULL, committed_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE INDEX ix_receipts_saga ON command_receipts (saga_id)""")
    op.execute("""CREATE TABLE outbox (
 event_id UUID PRIMARY KEY, command_id UUID NOT NULL REFERENCES command_receipts(command_id),
 saga_id UUID NOT NULL, event_type TEXT NOT NULL, payload JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE INDEX ix_outbox_saga ON outbox (saga_id, created_at)""")


def downgrade():
    op.drop_table("outbox")
    op.drop_table("command_receipts")
    op.drop_table("ledger")
    op.drop_table("payments")

