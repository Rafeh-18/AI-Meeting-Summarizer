from datetime import datetime, timedelta
import os
from uuid import uuid4

from sqlalchemy import case, update

from app.extensions import db
from app.models.meeting import Meeting
from ai.whisper import transcribe_audio
from ai.summarizer import summarize_transcript
from ai.embeddings import MeetingKnowledgeBase, answer_with_context, get_embedder
from groq import Groq
from flask import current_app
import logging
from app.utils.security import remove_owned_file


logger = logging.getLogger(__name__)
PROCESSABLE_STATUSES = {"uploaded", "failed"}
SAFE_PROCESSING_ERROR = "Processing failed. Please try again."
SAFE_RECOVERY_ERROR = "Processing was recovered after exceeding the processing timeout."
SAFE_RETRY_EXHAUSTED_ERROR = "Processing retries have been exhausted. Please try again later."
FENCED_PROCESSING_ERROR = "This processing attempt is no longer active."


def _claim_meeting(user_id, meeting_id):
    """Atomically claim an uploaded or failed meeting for one worker."""
    processing_token = str(uuid4())
    max_attempts = current_app.config["MAX_PROCESSING_ATTEMPTS"]
    statement = (
        update(Meeting)
        .where(
            Meeting.id == meeting_id,
            Meeting.user_id == user_id,
            Meeting.status.in_(PROCESSABLE_STATUSES),
            Meeting.processing_attempts < max_attempts,
        )
        .values(
            status="processing",
            processing_started_at=datetime.utcnow(),
            processing_token=processing_token,
            processing_attempts=Meeting.processing_attempts + 1,
            last_processing_error=None,
            processing_error=None,
            transcript_text=None,
            summary_text=None,
            key_points=None,
            decisions=None,
            risks=None,
            action_items=None,
            action_item_count=0,
            has_pdf=False,
        )
    )
    try:
        result = db.session.execute(statement)
        if result.rowcount != 1:
            db.session.rollback()
            meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
            if not meeting:
                return None, {"error": "Meeting not found"}, 404
            if meeting.status == "processed":
                return None, {"error": "Meeting is already processed."}, 409
            if (
                meeting.status == "failed"
                and meeting.processing_attempts >= max_attempts
            ):
                return None, {"error": SAFE_RETRY_EXHAUSTED_ERROR}, 409
            return None, {"error": "This meeting is already being processed."}, 409
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception(
            "Meeting processing claim failed", extra={"meeting_id": meeting_id}
        )
        return None, {"error": "Processing could not be started."}, 500

    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    return meeting, None, 200


def _mark_processing_failed(user_id, meeting_id, processing_token):
    """Persist failure state after rolling back the failed work transaction."""
    db.session.rollback()
    try:
        result = db.session.execute(
            update(Meeting)
            .where(
                Meeting.id == meeting_id,
                Meeting.user_id == user_id,
                Meeting.status == "processing",
                Meeting.processing_token == processing_token,
            )
            .values(
                status="failed",
                processing_started_at=None,
                processing_token=None,
                last_processing_error=case(
                    (Meeting.processing_attempts >= current_app.config["MAX_PROCESSING_ATTEMPTS"], SAFE_RETRY_EXHAUSTED_ERROR),
                    else_=SAFE_PROCESSING_ERROR,
                ),
                processing_error=case(
                    (Meeting.processing_attempts >= current_app.config["MAX_PROCESSING_ATTEMPTS"], SAFE_RETRY_EXHAUSTED_ERROR),
                    else_=SAFE_PROCESSING_ERROR,
                ),
            )
        )
        if result.rowcount != 1:
            db.session.rollback()
            logger.warning(
                "Skipped failure finalization for a stale processing token",
                extra={"meeting_id": meeting_id},
            )
            return "fenced"
        db.session.commit()
        return "failed"
    except Exception:
        db.session.rollback()
        logger.exception(
            "Could not persist meeting failure state", extra={"meeting_id": meeting_id}
        )
        return "error"


def _finalize_processing_success(user_id, meeting_id, processing_token, analysis, transcript_text):
    """Persist results only if this worker still owns the processing token."""
    result = db.session.execute(
        update(Meeting)
        .where(
            Meeting.id == meeting_id,
            Meeting.user_id == user_id,
            Meeting.status == "processing",
            Meeting.processing_token == processing_token,
        )
        .values(
            transcript_text=transcript_text,
            summary_text=analysis.get("summary", ""),
            key_points=analysis.get("key_points", []),
            decisions=analysis.get("decisions", []),
            risks=analysis.get("risks", []),
            action_items=analysis.get("action_items", []),
            action_item_count=len(analysis.get("action_items", []) or []),
            status="processed",
            processing_started_at=None,
            processing_token=None,
            processing_error=None,
            last_processing_error=None,
        )
    )
    if result.rowcount != 1:
        db.session.rollback()
        logger.warning(
            "Skipped successful finalization for a stale processing token",
            extra={"meeting_id": meeting_id},
        )
        return False
    db.session.commit()
    return True


def recover_stale_meetings(now=None):
    """Recover timed-out processing attempts using a conditional update."""
    now = now or datetime.utcnow()
    timeout_seconds = current_app.config["PROCESSING_STALE_TIMEOUT_SECONDS"]
    max_attempts = current_app.config["MAX_PROCESSING_ATTEMPTS"]
    cutoff = now - timedelta(seconds=timeout_seconds)
    try:
        candidates = (
            Meeting.query
            .filter(
                Meeting.status == "processing",
                Meeting.processing_started_at.isnot(None),
                Meeting.processing_started_at < cutoff,
                Meeting.processing_token.isnot(None),
            )
            .with_entities(
                Meeting.id,
                Meeting.user_id,
                Meeting.processing_token,
                Meeting.processing_attempts,
            )
            .all()
        )
        recovered = 0
        exhausted = 0
        for meeting_id, user_id, processing_token, attempts in candidates:
            result = db.session.execute(
                update(Meeting)
                .where(
                    Meeting.id == meeting_id,
                    Meeting.user_id == user_id,
                    Meeting.status == "processing",
                    Meeting.processing_started_at < cutoff,
                    Meeting.processing_token == processing_token,
                )
                .values(
                    status="failed",
                    processing_started_at=None,
                    processing_token=None,
                    last_processing_error=(
                        SAFE_RETRY_EXHAUSTED_ERROR
                        if attempts >= max_attempts
                        else SAFE_RECOVERY_ERROR
                    ),
                    processing_error=(
                        SAFE_RETRY_EXHAUSTED_ERROR
                        if attempts >= max_attempts
                        else SAFE_RECOVERY_ERROR
                    ),
                )
            )
            if result.rowcount == 1:
                recovered += 1
                if attempts >= max_attempts:
                    exhausted += 1
        db.session.commit()
        return {
            "examined": len(candidates),
            "recovered": recovered,
            "exhausted": exhausted,
        }
    except Exception:
        db.session.rollback()
        logger.exception("Stale meeting recovery transaction failed")
        raise


def process_meeting(user_id, meeting_id):
    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    if not meeting:
        return None, {"error": "Meeting not found"}, 404
    if not meeting.file_path:
        return None, {"error": "This meeting has no audio file to process."}, 400
    if meeting.status == "processed":
        return None, {"error": "Meeting is already processed."}, 409
    if meeting.status == "processing":
        return None, {"error": "This meeting is already being processed."}, 409
    if meeting.status not in PROCESSABLE_STATUSES:
        return None, {"error": "Meeting cannot be processed from its current state."}, 409
    if meeting.processing_attempts >= current_app.config["MAX_PROCESSING_ATTEMPTS"]:
        return None, {"error": SAFE_RETRY_EXHAUSTED_ERROR}, 409

    meeting, error, status = _claim_meeting(user_id, meeting_id)
    if error:
        return None, error, status
    processing_token = meeting.processing_token

    # A retry must not expose a PDF generated from an earlier result.
    remove_owned_file(
        os.path.join(current_app.config["PDF_FOLDER"], str(user_id), f"{meeting_id}.pdf"),
        current_app.config["PDF_FOLDER"],
    )

    try:
        transcript_text = transcribe_audio(meeting.file_path)
        analysis = summarize_transcript(transcript_text)

        if not _finalize_processing_success(
            user_id, meeting_id, processing_token, analysis, transcript_text
        ):
            return None, {"error": FENCED_PROCESSING_ERROR}, 409
        meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
        return meeting.to_dict(), None, 200
    except Exception:
        logger.exception("Meeting processing failed", extra={"meeting_id": meeting_id})
        failure_state = _mark_processing_failed(user_id, meeting_id, processing_token)
        if failure_state == "fenced":
            return None, {"error": FENCED_PROCESSING_ERROR}, 409
        return None, {"error": SAFE_PROCESSING_ERROR}, 500


def chat_with_meeting(user_id, meeting_id, question):
    """
    Answers a question about a meeting, grounded in its transcript, via
    local TF-IDF retrieval + the same Groq client ai/summarizer uses.

    Rebuilds the retrieval index on every call (cheap at this scale — see
    ai/embeddings/embedder.py docstring for why this is fine for now).
    """
    if not isinstance(question, str) or not question.strip():
        return None, {"error": "Question cannot be empty."}, 400
    if len(question.strip()) > 2000:
        return None, {"error": "Question is too long."}, 400

    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    if not meeting:
        return None, {"error": "Meeting not found"}, 404

    if not meeting.transcript_text:
        return None, {
            "error": "This meeting has no transcript yet. Process it first."
        }, 400

    try:
        kb = MeetingKnowledgeBase(embedder=get_embedder())
        kb.build(meeting.transcript_text)
        relevant_chunks = kb.query(question, top_k=4)

        client = Groq(api_key=current_app.config["GROQ_API_KEY"])
        answer = answer_with_context(question, relevant_chunks, client)

        return {"answer": answer, "sources": relevant_chunks}, None, 200

    except Exception:
        logger.exception("Meeting chat failed", extra={"meeting_id": meeting_id})
        return None, {"error": "Chat failed. Please try again."}, 500
