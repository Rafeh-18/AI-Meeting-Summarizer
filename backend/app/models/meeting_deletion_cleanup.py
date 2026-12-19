from datetime import datetime

from app.extensions import db


class MeetingDeletionCleanup(db.Model):
    __tablename__ = "meeting_deletion_cleanups"
    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "original_meeting_id",
            name="uq_meeting_deletion_cleanup_user_meeting",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    original_meeting_id = db.Column(db.Integer, nullable=False, index=True)
    audio_path = db.Column(db.String(500), nullable=True)
    pdf_path = db.Column(db.String(500), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    attempt_count = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    last_cleanup_error = db.Column(db.Text, nullable=True)
