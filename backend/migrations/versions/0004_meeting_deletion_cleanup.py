"""Add durable meeting deletion cleanup records."""

from alembic import op
import sqlalchemy as sa


revision = "0004_meeting_deletion_cleanup"
down_revision = "0003_processing_recovery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "meeting_deletion_cleanups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("original_meeting_id", sa.Integer(), nullable=False),
        sa.Column("audio_path", sa.String(length=500), nullable=True),
        sa.Column("pdf_path", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("last_cleanup_error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "original_meeting_id",
            name="uq_meeting_deletion_cleanup_user_meeting",
        ),
    )
    op.create_index(
        "ix_meeting_deletion_cleanups_user_id",
        "meeting_deletion_cleanups",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_meeting_deletion_cleanups_original_meeting_id",
        "meeting_deletion_cleanups",
        ["original_meeting_id"],
        unique=False,
    )


def downgrade():
    op.drop_index(
        "ix_meeting_deletion_cleanups_original_meeting_id",
        table_name="meeting_deletion_cleanups",
    )
    op.drop_index(
        "ix_meeting_deletion_cleanups_user_id",
        table_name="meeting_deletion_cleanups",
    )
    op.drop_table("meeting_deletion_cleanups")
