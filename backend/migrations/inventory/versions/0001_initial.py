"""Initial immutable migration for the inventory store."""
from alembic import op

revision = "inventory_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE stock (
 sku TEXT PRIMARY KEY, available INTEGER NOT NULL CHECK (available >= 0),
 reserved INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0),
 sold INTEGER NOT NULL DEFAULT 0 CHECK (sold >= 0),
 initial_total INTEGER NOT NULL CHECK (initial_total >= 0),
 version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK (available + reserved + sold = initial_total)
)""")
    op.execute("""CREATE TABLE reservations (
 reservation_id UUID PRIMARY KEY, saga_id UUID NOT NULL, sku TEXT NOT NULL REFERENCES stock(sku),
 qty INTEGER NOT NULL CHECK (qty > 0),
 state TEXT NOT NULL CHECK (state IN ('HELD','COMMITTED','RELEASED','RESTOCKED')),
 version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE (saga_id, sku)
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
    op.drop_table("reservations")
    op.drop_table("stock")

