"""Persist versions of acknowledged mobile actions for safe batch continuation."""
import sqlalchemy as sa
from alembic import op

revision = "0006_sync_chain"
down_revision = "0005_operational_incidents"
branch_labels = None
depends_on = None


def upgrade():
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("worklogs")}
    for name in ("base_version", "applied_version"):
        if name not in columns:
            op.add_column("worklogs", sa.Column(name, sa.Integer(), nullable=True))


def downgrade():
    for name in ("applied_version", "base_version"):
        op.drop_column("worklogs", name)
