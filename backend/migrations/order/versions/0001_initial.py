"""Initial immutable migration for the order store."""
from alembic import op

revision = "order_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE products (
 sku TEXT PRIMARY KEY, name TEXT NOT NULL, price_minor BIGINT NOT NULL CHECK (price_minor >= 0),
 currency TEXT NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'), active BOOLEAN NOT NULL DEFAULT TRUE,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE orders (
 order_id UUID PRIMARY KEY, saga_id UUID NOT NULL UNIQUE, customer_id TEXT NOT NULL,
 amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
 state TEXT NOT NULL CHECK (state IN ('PENDING','CONFIRMED','CANCELLED')),
 version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")
    op.execute("""CREATE TABLE order_items (
 item_id UUID PRIMARY KEY, order_id UUID NOT NULL REFERENCES orders(order_id),
 sku TEXT NOT NULL REFERENCES products(sku), qty INTEGER NOT NULL CHECK (qty > 0),
 unit_price_minor BIGINT NOT NULL CHECK (unit_price_minor >= 0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE (order_id, sku)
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
    op.drop_table("order_items")
    op.drop_table("orders")
    op.drop_table("products")

