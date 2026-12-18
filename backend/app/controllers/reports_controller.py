import os
import logging
from flask import current_app
from app.extensions import db
from app.models.meeting import Meeting
from ai.pdf import generate_meeting_report

logger = logging.getLogger(__name__)


def generate_pdf_for_meeting(user_id, meeting_id):
    """
    Renders (or re-renders) the PDF report for a meeting and returns the
    filesystem path to it. Regenerates on every call rather than caching a
    pdf_path on the Meeting row, so no new column / migration is needed
    before Alembic is set up.
    """
    meeting = Meeting.query.filter_by(id=meeting_id, user_id=user_id).first()
    if not meeting:
        return None, {"error": "Meeting not found"}, 404

    if meeting.status != "processed":
        return None, {
            "error": "This meeting hasn't finished AI processing yet."
        }, 400

    pdf_dir = os.path.join(current_app.config["PDF_FOLDER"], str(user_id))
    os.makedirs(pdf_dir, exist_ok=True)
    output_path = os.path.join(pdf_dir, f"{meeting.id}.pdf")

    try:
        generate_meeting_report(meeting.to_dict(), output_path)
    except Exception:
        logger.exception("PDF generation failed", extra={"meeting_id": meeting_id})
        return None, {"error": "The PDF report could not be generated."}, 500

    if not meeting.has_pdf:
        meeting.has_pdf = True
        db.session.commit()

    return output_path, None, 200
