import logging

from app.extensions import db
from app.models.chat_message import ChatMessage
from app.models.meeting import Meeting
from ai.chat import ask_about_meeting


logger = logging.getLogger(__name__)
MAX_CHAT_MESSAGE_LENGTH = 2000


def get_chat_history(user_id, meeting_id):
    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    if not meeting:
        return None, {"error": "Meeting not found"}, 404

    messages = (
        ChatMessage.query.filter_by(meeting_id=meeting_id, user_id=user_id)
        .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        .all()
    )
    return [message.to_dict() for message in messages], None, 200


def send_chat_message(user_id, meeting_id, text):
    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    if not meeting:
        return None, {"error": "Meeting not found"}, 404
    if meeting.status != "processed":
        return None, {
            "error": "This meeting has not been summarized yet. Process it first."
        }, 400
    if not isinstance(text, str) or not text.strip():
        return None, {"error": "Message cannot be empty."}, 400

    text = text.strip()
    if len(text) > MAX_CHAT_MESSAGE_LENGTH:
        return None, {"error": "Message is too long."}, 400

    history_rows = (
        ChatMessage.query.filter_by(meeting_id=meeting_id, user_id=user_id)
        .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        .all()
    )
    history = [{"role": row.role, "content": row.content} for row in history_rows]
    user_message = ChatMessage(
        meeting_id=meeting_id, user_id=user_id, role="user", content=text
    )
    db.session.add(user_message)
    db.session.flush()

    try:
        reply = ask_about_meeting(meeting.to_dict(), history, text)
        assistant_message = ChatMessage(
            meeting_id=meeting_id,
            user_id=user_id,
            role="assistant",
            content=reply,
        )
        db.session.add(assistant_message)
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("Meeting chat failed", extra={"meeting_id": meeting_id})
        return None, {"error": "Chat failed. Please try again."}, 500

    return {
        "user_message": user_message.to_dict(),
        "assistant_message": assistant_message.to_dict(),
    }, None, 200
