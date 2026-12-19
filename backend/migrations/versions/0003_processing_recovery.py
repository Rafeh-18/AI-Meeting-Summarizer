"""Add processing fencing token for recovery-safe finalization."""

from alembic import op
import sqlalchemy as sa


revision = "0003_processing_recovery"
down_revision = "0002_processing_state"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "meetings",
        sa.Column("processing_token", sa.String(length=36), nullable=True),
    )


def downgrade():
    op.drop_column("meetings", "processing_token")
