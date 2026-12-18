from datetime import datetime, timedelta
from app.extensions import db
from app.models.meeting import Meeting
from app.models.chat_message import ChatMessage
import os
from flask import current_app
from app.utils.audio import get_duration_seconds
from app.utils.security import remove_owned_file, validate_upload


def create_meeting_from_file(user_id, file_storage, title=None):
    file_path, error = validate_upload(file_storage, user_id)
    if error:
        return None, error

    duration = get_duration_seconds(file_path)
    if duration > current_app.config["MAX_MEETING_DURATION_SECONDS"]:
        remove_owned_file(file_path, current_app.config["UPLOAD_FOLDER"])
        return None, {"errors": {"file": "The meeting exceeds the maximum duration."}}

    raw_title = (title or "").strip()
    if len(raw_title) > current_app.config["MAX_MEETING_TITLE_LENGTH"]:
        remove_owned_file(file_path, current_app.config["UPLOAD_FOLDER"])
        return None, {"errors": {"title": "Meeting title is too long."}}
    resolved_title = raw_title or "Untitled meeting"
    meeting = Meeting(
        user_id=user_id,
        title=resolved_title,
        status="uploaded",
        duration_seconds=duration,
        participant_count=0,
        action_item_count=0,
        has_pdf=False,
        file_path=file_path,
        meeting_date=datetime.utcnow(),
    )
    try:
        db.session.add(meeting)
        db.session.commit()
    except Exception:
        db.session.rollback()
        remove_owned_file(file_path, current_app.config["UPLOAD_FOLDER"])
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
    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    if not meeting:
        return False
    file_path = meeting.file_path
    ChatMessage.query.filter_by(meeting_id=meeting_id, user_id=user_id).delete(
        synchronize_session=False
    )
    db.session.delete(meeting)
    db.session.commit()
    remove_owned_file(file_path, current_app.config["UPLOAD_FOLDER"])
    remove_owned_file(
        os.path.join(current_app.config["PDF_FOLDER"], str(user_id), f"{meeting_id}.pdf"),
        current_app.config["PDF_FOLDER"],
    )
    return True

def get_meeting_by_id(user_id, meeting_id):
    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    return meeting.to_dict() if meeting else None
