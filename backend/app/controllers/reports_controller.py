import os
import logging
import tempfile
from pathlib import Path
from flask import current_app
from app.extensions import db
from app.models.meeting import Meeting
from ai.pdf import generate_meeting_report

logger = logging.getLogger(__name__)


def _pdf_is_valid(path):
    """Check that a generated file has the minimum readable PDF markers."""
    try:
        candidate = Path(path)
        if not candidate.is_file():
            return False
        size = candidate.stat().st_size
        if size == 0:
            return False
        with candidate.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                return False
            stream.seek(max(0, size - 4096))
            return b"%%EOF" in stream.read()
    except OSError:
        return False


def _cleanup_temporary_pdf(path, meeting_id, pdf_root):
    if not path:
        return
    try:
        candidate = Path(path).resolve()
        root = Path(pdf_root).resolve()
        if root not in candidate.parents:
            logger.warning(
                "Refused temporary PDF cleanup outside configured root",
                extra={"meeting_id": meeting_id},
            )
            return
        if os.path.exists(path):
            os.unlink(path)
    except OSError:
        logger.exception(
            "Could not remove temporary PDF",
            extra={"meeting_id": meeting_id, "temporary_path": path},
        )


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

    pdf_root = Path(current_app.config["PDF_FOLDER"]).resolve()
    pdf_dir = (pdf_root / str(user_id)).resolve()
    if pdf_root not in pdf_dir.parents:
        logger.error("Invalid PDF storage directory", extra={"meeting_id": meeting_id})
        return None, {"error": "The PDF report could not be generated."}, 500

    os.makedirs(pdf_dir, exist_ok=True)
    output_path = pdf_dir / f"{meeting.id}.pdf"
    temporary_path = None

    try:
        try:
            temporary_fd, temporary_path = tempfile.mkstemp(
                prefix=f".{meeting.id}-", suffix=".pdf.tmp", dir=pdf_dir
            )
            os.close(temporary_fd)
            generate_meeting_report(meeting.to_dict(), temporary_path)
            if not _pdf_is_valid(temporary_path):
                logger.warning(
                    "Generated PDF failed validation",
                    extra={"meeting_id": meeting_id},
                )
                return None, {"error": "The PDF report could not be generated."}, 500

            os.replace(temporary_path, output_path)
            temporary_path = None
        except Exception:
            logger.exception("PDF generation failed", extra={"meeting_id": meeting_id})
            return None, {"error": "The PDF report could not be generated."}, 500

        try:
            if not meeting.has_pdf:
                meeting.has_pdf = True
                db.session.commit()
        except Exception:
            db.session.rollback()
            logger.exception(
                "PDF generated but metadata commit failed",
                extra={"meeting_id": meeting_id},
            )
            return None, {"error": "The PDF report could not be generated."}, 500
    finally:
        _cleanup_temporary_pdf(temporary_path, meeting_id, pdf_root)

    return str(output_path), None, 200
