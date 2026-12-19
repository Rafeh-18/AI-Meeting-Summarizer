"""Add reliable meeting processing state fields."""

from alembic import op
import sqlalchemy as sa


revision = "0002_processing_state"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "meetings",
        sa.Column("processing_started_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "meetings",
        sa.Column(
            "processing_attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "meetings",
        sa.Column("last_processing_error", sa.Text(), nullable=True),
    )


def downgrade():
    op.drop_column("meetings", "last_processing_error")
    op.drop_column("meetings", "processing_attempts")
    op.drop_column("meetings", "processing_started_at")
