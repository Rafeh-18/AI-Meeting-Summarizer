from app.extensions import db
from app.models.meeting import Meeting
from ai.whisper import transcribe_audio
from ai.summarizer import summarize_transcript
from ai.embeddings import MeetingKnowledgeBase, answer_with_context, get_embedder
from groq import Groq
from flask import current_app
import logging


logger = logging.getLogger(__name__)


def process_meeting(user_id, meeting_id):

    meeting = Meeting.query.filter_by(
        id=meeting_id,
        user_id=user_id
    ).first()


    if not meeting:
        return None, {
            "error": "Meeting not found"
        }, 404

    if meeting.status == "processing":
        return None, {"error": "This meeting is already being processed."}, 409


    if not meeting.file_path:
        return None, {
            "error": "This meeting has no audio file to process."
        }, 400


    try:
        # Update status
        meeting.status = "processing"
        meeting.processing_error = None
        db.session.commit()


        transcript_text = transcribe_audio(
            meeting.file_path
        )

        analysis = summarize_transcript(
            transcript_text
        )


        # Save results
        meeting.transcript_text = transcript_text

        meeting.summary_text = analysis.get(
            "summary",
            ""
        )

        meeting.key_points = analysis.get(
            "key_points",
            []
        )

        meeting.decisions = analysis.get(
            "decisions",
            []
        )

        meeting.risks = analysis.get(
            "risks",
            []
        )

        meeting.action_items = analysis.get(
            "action_items",
            []
        )

        meeting.action_item_count = len(
            meeting.action_items or []
        )

        meeting.status = "processed"

        db.session.commit()


        return meeting.to_dict(), None, 200


    except Exception as e:

        logger.exception("Meeting processing failed", extra={"meeting_id": meeting_id})


        meeting.status = "uploaded"

        meeting.processing_error = "Processing failed. Please try again."

        db.session.commit()


        return None, {"error": "Processing failed. Please try again."}, 500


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
