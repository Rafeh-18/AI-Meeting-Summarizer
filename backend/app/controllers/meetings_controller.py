from datetime import datetime, timedelta
from app.extensions import db
from app.models.meeting import Meeting
from app.models.chat_message import ChatMessage
from app.models.meeting_deletion_cleanup import MeetingDeletionCleanup
import os
from flask import current_app
from app.utils.audio import get_duration_seconds
from app.utils.security import publish_upload, remove_owned_file, validate_upload


def create_meeting_from_file(user_id, file_storage, title=None):
    file_path, error = validate_upload(file_storage, user_id)
    if error:
        return None, error

    temporary_path = file_path
    duration = get_duration_seconds(temporary_path)
    if duration is None or duration <= 0:
        remove_owned_file(
            temporary_path,
            current_app.config["UPLOAD_FOLDER"],
            context="unreadable audio cleanup",
        )
        return None, {"errors": {"file": "The uploaded audio could not be read."}}
    if duration > current_app.config["MAX_MEETING_DURATION_SECONDS"]:
        remove_owned_file(
            temporary_path,
            current_app.config["UPLOAD_FOLDER"],
            context="over-duration upload cleanup",
        )
        return None, {"errors": {"file": "The meeting exceeds the maximum duration."}}

    raw_title = (title or "").strip()
    if len(raw_title) > current_app.config["MAX_MEETING_TITLE_LENGTH"]:
        remove_owned_file(
            temporary_path,
            current_app.config["UPLOAD_FOLDER"],
            context="invalid title upload cleanup",
        )
        return None, {"errors": {"title": "Meeting title is too long."}}
    resolved_title = raw_title or "Untitled meeting"
    published_path = None
    try:
        published_path = publish_upload(temporary_path, user_id)
        meeting = Meeting(
            user_id=user_id,
            title=resolved_title,
            status="uploaded",
            duration_seconds=duration,
            participant_count=0,
            action_item_count=0,
            has_pdf=False,
            file_path=published_path,
            meeting_date=datetime.utcnow(),
        )
        db.session.add(meeting)
        db.session.commit()
    except Exception:
        db.session.rollback()
        remove_owned_file(
            published_path,
            current_app.config["UPLOAD_FOLDER"],
            context="database failure upload cleanup",
        )
        if published_path:
            remove_owned_file(
                temporary_path,
                current_app.config["UPLOAD_FOLDER"],
                context="database failure temporary upload cleanup",
            )
        else:
            remove_owned_file(
                temporary_path,
                current_app.config["UPLOAD_FOLDER"],
                context="database failure upload cleanup",
            )
        raise
    return meeting.to_dict(), None


def get_meetings_for_user(user_id):
    meetings = (
        Meeting.query.filter_by(user_id=user_id)
        .order_by(Meeting.meeting_date.desc())
        .all()
    )
    return [m.to_dict() for m in meetings]


def get_stats_for_user(user_id):
    meetings = Meeting.query.filter_by(user_id=user_id).all()
    week_ago = datetime.utcnow() - timedelta(days=7)

    total_meetings = len(meetings)
    meetings_this_week = sum(1 for m in meetings if m.created_at >= week_ago)

    total_seconds = sum(m.duration_seconds for m in meetings)
    seconds_this_week = sum(m.duration_seconds for m in meetings if m.created_at >= week_ago)

    total_action_items = sum(m.action_item_count for m in meetings)
    open_action_items = sum(
        m.action_item_count for m in meetings if m.status != "processed"
    )

    total_pdfs = sum(1 for m in meetings if m.has_pdf)
    pdfs_this_week = sum(1 for m in meetings if m.has_pdf and m.created_at >= week_ago)

    return {
        "total_meetings": total_meetings,
        "meetings_this_week": meetings_this_week,
        "hours_recorded": round(total_seconds / 3600, 1),
        "hours_this_week": round(seconds_this_week / 3600, 1),
        "action_items": total_action_items,
        "open_action_items": open_action_items,
        "pdf_reports": total_pdfs,
        "pdfs_this_week": pdfs_this_week,
    }


def create_meeting(user_id, data):
    title = (data.get("title") or "Untitled meeting").strip()
    if not title:
        title = "Untitled meeting"
    if len(title) > current_app.config["MAX_MEETING_TITLE_LENGTH"]:
        return None, {"errors": {"title": "Meeting title is too long."}}
    meeting = Meeting(
        user_id=user_id,
        title=title,
        status="uploaded",
        duration_seconds=0,
        participant_count=0,
        action_item_count=0,
        has_pdf=False,
        meeting_date=datetime.utcnow(),
    )
    db.session.add(meeting)
    db.session.commit()
    return meeting.to_dict(), None


def delete_meeting(user_id, meeting_id):
    meeting = (
        Meeting.query.filter_by(id=meeting_id, user_id=user_id)
        .with_for_update()
        .first()
    )
    if not meeting:
        return False
    file_path = meeting.file_path
    pdf_path = os.path.join(
        current_app.config["PDF_FOLDER"], str(user_id), f"{meeting_id}.pdf"
    )
    cleanup = MeetingDeletionCleanup(
        user_id=user_id,
        original_meeting_id=meeting_id,
        audio_path=file_path,
        pdf_path=pdf_path,
        status="pending",
        attempt_count=0,
    )
    try:
        db.session.add(cleanup)
        ChatMessage.query.filter_by(meeting_id=meeting_id, user_id=user_id).delete(
            synchronize_session=False
        )
        db.session.delete(meeting)
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Meeting deletion transaction failed")
        raise

    process_deletion_cleanup(cleanup.id)
    return True


def process_deletion_cleanup(cleanup_id):
    """Attempt one cleanup record while retaining it for safe retries."""
    try:
        cleanup = (
            MeetingDeletionCleanup.query.filter_by(id=cleanup_id)
            .with_for_update()
            .first()
        )
        if not cleanup or cleanup.status == "completed":
            db.session.rollback()
            return {"status": "completed", "attempted": False}

        cleanup.attempt_count += 1
        cleanup.last_cleanup_error = None
        audio_ok = remove_owned_file(
            cleanup.audio_path,
            current_app.config["UPLOAD_FOLDER"],
            context="meeting deletion audio cleanup",
        )
        pdf_ok = remove_owned_file(
            cleanup.pdf_path,
            current_app.config["PDF_FOLDER"],
            context="meeting deletion PDF cleanup",
        )
        if audio_ok and pdf_ok:
            cleanup.status = "completed"
            cleanup.last_cleanup_error = None
            result = {"status": "completed", "attempted": True}
        else:
            cleanup.status = "pending"
            cleanup.last_cleanup_error = "One or more managed files could not be removed."
            result = {"status": "pending", "attempted": True}
        db.session.commit()
        return result
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Meeting deletion cleanup attempt failed")
        return {"status": "pending", "attempted": True, "failed": True}


def retry_pending_deletion_cleanups():
    cleanup_ids = [
        cleanup.id
        for cleanup in MeetingDeletionCleanup.query.filter_by(status="pending")
        .order_by(MeetingDeletionCleanup.id)
        .all()
    ]
    completed = 0
    pending = 0
    failed_attempts = 0
    for cleanup_id in cleanup_ids:
        result = process_deletion_cleanup(cleanup_id)
        if result["status"] == "completed":
            completed += 1
        else:
            pending += 1
            failed_attempts += 1
    return {
        "examined": len(cleanup_ids),
        "completed": completed,
        "pending": pending,
        "failed_attempts": failed_attempts,
    }

def get_meeting_by_id(user_id, meeting_id):
    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    return meeting.to_dict() if meeting else None
