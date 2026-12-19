from pathlib import Path

from app.controllers import reports_controller
from app.extensions import db
from app.models.meeting import Meeting

from .conftest import register


VALID_PDF = b"%PDF-1.7\n1 0 obj\nendobj\n%%EOF\n"


def create_processed_meeting(app, user_id):
    with app.app_context():
        meeting = Meeting(
            user_id=user_id,
            title="PDF test",
            status="processed",
            summary_text="Summary",
        )
        db.session.add(meeting)
        db.session.commit()
        return meeting.id


def test_successful_pdf_generation_cleans_temp_and_sets_has_pdf(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])
    generated_paths = []

    def generate(meeting, output_path):
        generated_paths.append(Path(output_path))
        Path(output_path).write_bytes(VALID_PDF)

    monkeypatch.setattr(reports_controller, "generate_meeting_report", generate)

    with app.app_context():
        path, error, status = reports_controller.generate_pdf_for_meeting(
            user["id"], meeting_id
        )
        meeting = db.session.get(Meeting, meeting_id)

    final_path = Path(path)
    assert status == 200
    assert error is None
    assert final_path.read_bytes() == VALID_PDF
    assert meeting.has_pdf is True
    assert generated_paths[0] != final_path
    assert generated_paths[0].parent == final_path.parent
    assert not generated_paths[0].exists()
    assert not list(final_path.parent.glob("*.pdf.tmp"))


def test_partial_generation_preserves_existing_pdf(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])
    final_path = Path(app.config["PDF_FOLDER"]) / str(user["id"]) / f"{meeting_id}.pdf"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(VALID_PDF)

    def generate(meeting, output_path):
        Path(output_path).write_bytes(b"%PDF-1.7\npartial")
        raise RuntimeError("generation failed")

    monkeypatch.setattr(reports_controller, "generate_meeting_report", generate)

    with app.app_context():
        path, error, status = reports_controller.generate_pdf_for_meeting(
            user["id"], meeting_id
        )

    assert path is None
    assert status == 500
    assert error == {"error": "The PDF report could not be generated."}
    assert final_path.read_bytes() == VALID_PDF
    assert not list(final_path.parent.glob("*.pdf.tmp"))


def test_invalid_or_empty_pdf_preserves_existing_pdf(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])
    final_path = Path(app.config["PDF_FOLDER"]) / str(user["id"]) / f"{meeting_id}.pdf"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(VALID_PDF)

    monkeypatch.setattr(
        reports_controller,
        "generate_meeting_report",
        lambda meeting, output_path: Path(output_path).write_bytes(
            b"not a pdf %%EOF"
        ),
    )

    with app.app_context():
        path, error, status = reports_controller.generate_pdf_for_meeting(
            user["id"], meeting_id
        )

    assert path is None
    assert status == 500
    assert final_path.read_bytes() == VALID_PDF
    assert not list(final_path.parent.glob("*.pdf.tmp"))


def test_database_commit_failure_retains_replaced_pdf(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])
    final_path = Path(app.config["PDF_FOLDER"]) / str(user["id"]) / f"{meeting_id}.pdf"

    monkeypatch.setattr(
        reports_controller,
        "generate_meeting_report",
        lambda meeting, output_path: Path(output_path).write_bytes(VALID_PDF),
    )

    def fail_commit():
        raise RuntimeError("metadata commit failed")

    with app.app_context():
        monkeypatch.setattr(db.session, "commit", fail_commit)
        path, error, status = reports_controller.generate_pdf_for_meeting(
            user["id"], meeting_id
        )
        meeting = db.session.get(Meeting, meeting_id)

    assert path is None
    assert status == 500
    assert error == {"error": "The PDF report could not be generated."}
    assert final_path.read_bytes() == VALID_PDF
    assert meeting.has_pdf is False


def test_temporary_cleanup_failure_does_not_remove_existing_pdf(
    client, app, monkeypatch
):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])
    final_path = Path(app.config["PDF_FOLDER"]) / str(user["id"]) / f"{meeting_id}.pdf"
    final_path.parent.mkdir(parents=True)
    final_path.write_bytes(VALID_PDF)

    monkeypatch.setattr(
        reports_controller,
        "generate_meeting_report",
        lambda meeting, output_path: (_ for _ in ()).throw(
            RuntimeError("generation failed")
        ),
    )
    real_unlink = reports_controller.os.unlink

    def fail_temp_unlink(path):
        if str(path).endswith(".pdf.tmp"):
            raise OSError("cleanup failed")
        return real_unlink(path)

    monkeypatch.setattr(reports_controller.os, "unlink", fail_temp_unlink)

    with app.app_context():
        path, error, status = reports_controller.generate_pdf_for_meeting(
            user["id"], meeting_id
        )

    assert path is None
    assert status == 500
    assert error == {"error": "The PDF report could not be generated."}
    assert final_path.read_bytes() == VALID_PDF
    temporary_files = list(final_path.parent.glob("*.pdf.tmp"))
    for temporary_path in temporary_files:
        real_unlink(temporary_path)


def test_repeated_generation_uses_distinct_temporary_paths(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])
    generated_paths = []

    def generate(meeting, output_path):
        generated_paths.append(Path(output_path))
        Path(output_path).write_bytes(VALID_PDF)

    monkeypatch.setattr(reports_controller, "generate_meeting_report", generate)

    with app.app_context():
        first = reports_controller.generate_pdf_for_meeting(user["id"], meeting_id)
        second = reports_controller.generate_pdf_for_meeting(user["id"], meeting_id)

    assert first[2] == 200
    assert second[2] == 200
    assert generated_paths[0] != generated_paths[1]
