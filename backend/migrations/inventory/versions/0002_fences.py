"""Local per-saga monotonic fence."""
from alembic import op

revision = "inventory_0002"
down_revision = "inventory_0001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE saga_fences (
 saga_id UUID PRIMARY KEY, token BIGINT NOT NULL CHECK (token > 0),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)""")


def downgrade():
    op.drop_table("saga_fences")

