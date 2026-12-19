from pathlib import Path

from app.controllers import meetings_controller
from app.extensions import db
from app.models.chat_message import ChatMessage
from app.models.meeting import Meeting
from app.models.meeting_deletion_cleanup import MeetingDeletionCleanup

from .conftest import csrf, register


def protected_headers(client):
    token = client.get_cookie("csrf_access_token")
    return {"X-CSRF-TOKEN": token.value if token else ""}


def create_meeting_with_assets(app, user_id, include_chat=True):
    with app.app_context():
        upload_dir = Path(app.config["UPLOAD_FOLDER"]) / str(user_id)
        pdf_dir = Path(app.config["PDF_FOLDER"]) / str(user_id)
        upload_dir.mkdir(parents=True)
        pdf_dir.mkdir(parents=True)
        meeting = Meeting(
            user_id=user_id,
            title="Deletion test",
            status="uploaded",
            file_path=str(upload_dir / "audio.wav"),
        )
        db.session.add(meeting)
        db.session.flush()
        if include_chat:
            db.session.add(
                ChatMessage(
                    meeting_id=meeting.id,
                    user_id=user_id,
                    role="user",
                    content="Keep this isolated.",
                )
            )
        db.session.commit()
        audio = upload_dir / "audio.wav"
        pdf = pdf_dir / f"{meeting.id}.pdf"
        audio.write_bytes(b"audio")
        pdf.write_bytes(b"pdf")
        return meeting.id, audio, pdf


def cleanup_record(app, meeting_id):
    with app.app_context():
        return MeetingDeletionCleanup.query.filter_by(
            original_meeting_id=meeting_id
        ).one()


def test_successful_deletion_removes_assets_chat_and_completes_ledger(client, app):
    user = register(client)
    meeting_id, audio, pdf = create_meeting_with_assets(app, user["id"])

    response = client.delete(
        f"/api/meetings/{meeting_id}", headers=protected_headers(client)
    )

    assert response.status_code == 200
    assert not audio.exists()
    assert not pdf.exists()
    with app.app_context():
        assert Meeting.query.get(meeting_id) is None
        assert ChatMessage.query.filter_by(meeting_id=meeting_id).count() == 0
        record = cleanup_record(app, meeting_id)
        assert record.status == "completed"
        assert record.attempt_count == 1


def test_missing_assets_are_idempotently_completed(client, app):
    user = register(client)
    meeting_id, audio, pdf = create_meeting_with_assets(app, user["id"])
    audio.unlink()
    pdf.unlink()

    response = client.delete(
        f"/api/meetings/{meeting_id}", headers=protected_headers(client)
    )

    assert response.status_code == 200
    assert cleanup_record(app, meeting_id).status == "completed"


def test_audio_failure_keeps_pending_and_still_removes_pdf(client, app, monkeypatch):
    user = register(client)
    meeting_id, audio, pdf = create_meeting_with_assets(app, user["id"], False)
    real_remove = meetings_controller.remove_owned_file

    def fail_audio(path, root, *, context):
        if Path(path) == audio:
            return False
        return real_remove(path, root, context=context)

    monkeypatch.setattr(meetings_controller, "remove_owned_file", fail_audio)
    response = client.delete(
        f"/api/meetings/{meeting_id}", headers=protected_headers(client)
    )

    assert response.status_code == 200
    assert audio.exists()
    assert not pdf.exists()
    record = cleanup_record(app, meeting_id)
    assert record.status == "pending"
    assert record.last_cleanup_error == "One or more managed files could not be removed."


def test_pdf_failure_keeps_pending_and_still_removes_audio(client, app, monkeypatch):
    user = register(client)
    meeting_id, audio, pdf = create_meeting_with_assets(app, user["id"], False)
    real_remove = meetings_controller.remove_owned_file

    def fail_pdf(path, root, *, context):
        if Path(path) == pdf:
            return False
        return real_remove(path, root, context=context)

    monkeypatch.setattr(meetings_controller, "remove_owned_file", fail_pdf)
    response = client.delete(
        f"/api/meetings/{meeting_id}", headers=protected_headers(client)
    )

    assert response.status_code == 200
    assert not audio.exists()
    assert pdf.exists()
    assert cleanup_record(app, meeting_id).status == "pending"


def test_both_cleanup_failures_are_pending_without_sensitive_error(client, app, monkeypatch):
    user = register(client)
    meeting_id, audio, pdf = create_meeting_with_assets(app, user["id"], False)
    monkeypatch.setattr(meetings_controller, "remove_owned_file", lambda *args, **kwargs: False)

    response = client.delete(
        f"/api/meetings/{meeting_id}", headers=protected_headers(client)
    )

    assert response.status_code == 200
    assert audio.exists()
    assert pdf.exists()
    record = cleanup_record(app, meeting_id)
    assert record.status == "pending"
    assert str(audio) not in record.last_cleanup_error
    assert str(pdf) not in record.last_cleanup_error


def test_database_commit_failure_rolls_back_without_filesystem_cleanup(
    client, app, monkeypatch
):
    user = register(client)
    meeting_id, audio, pdf = create_meeting_with_assets(app, user["id"], False)
    cleanup_called = False

    def fail_cleanup(*args, **kwargs):
        nonlocal cleanup_called
        cleanup_called = True
        return True

    def fail_commit():
        raise RuntimeError("simulated database failure")

    monkeypatch.setattr(meetings_controller, "remove_owned_file", fail_cleanup)
    monkeypatch.setattr(db.session, "commit", fail_commit)
    response = client.delete(
        f"/api/meetings/{meeting_id}", headers=protected_headers(client)
    )

    assert response.status_code == 500
    assert response.get_json() == {"error": "An internal server error occurred."}
    assert not cleanup_called
    assert audio.exists()
    assert pdf.exists()
    with app.app_context():
        assert Meeting.query.get(meeting_id) is not None
        assert MeetingDeletionCleanup.query.filter_by(
            original_meeting_id=meeting_id
        ).count() == 0


def test_pending_cleanup_retry_is_idempotent_and_reports_counts(client, app, monkeypatch):
    user = register(client)
    meeting_id, audio, pdf = create_meeting_with_assets(app, user["id"], False)
    monkeypatch.setattr(meetings_controller, "remove_owned_file", lambda *args, **kwargs: False)
    client.delete(f"/api/meetings/{meeting_id}", headers=protected_headers(client))
    monkeypatch.undo()

    with app.app_context():
        result = meetings_controller.retry_pending_deletion_cleanups()
        assert result == {
            "examined": 1,
            "completed": 1,
            "pending": 0,
            "failed_attempts": 0,
        }
        assert not audio.exists()
        assert not pdf.exists()
        assert cleanup_record(app, meeting_id).status == "completed"


def test_cleanup_status_commit_failure_leaves_deleted_files_recoverable(
    client, app, monkeypatch
):
    user = register(client)
    meeting_id, audio, pdf = create_meeting_with_assets(app, user["id"], False)
    with app.app_context():
        record = MeetingDeletionCleanup(
            user_id=user["id"],
            original_meeting_id=meeting_id,
            audio_path=str(audio),
            pdf_path=str(pdf),
            status="pending",
        )
        db.session.add(record)
        db.session.commit()
        record_id = record.id

        def fail_commit():
            raise RuntimeError("status commit failure")

        monkeypatch.setattr(db.session, "commit", fail_commit)
        result = meetings_controller.process_deletion_cleanup(record_id)
        assert result["status"] == "pending"
        assert not audio.exists()
        assert not pdf.exists()
        monkeypatch.undo()
        db.session.refresh(record)
        assert record.status == "pending"


def test_cleanup_outside_roots_remains_pending(client, app):
    user = register(client)
    outside = Path(app.instance_path).parent / "outside-managed-file"
    outside.write_bytes(b"do not delete")
    with app.app_context():
        record = MeetingDeletionCleanup(
            user_id=user["id"],
            original_meeting_id=9999,
            audio_path=str(outside),
            pdf_path=str(outside),
            status="pending",
        )
        db.session.add(record)
        db.session.commit()
        result = meetings_controller.process_deletion_cleanup(record.id)
        assert result["status"] == "pending"
        assert outside.exists()
        assert record.last_cleanup_error == "One or more managed files could not be removed."
    outside.unlink()


def test_repeated_deletion_returns_not_found_after_first_success(client, app):
    user = register(client)
    meeting_id, _, _ = create_meeting_with_assets(app, user["id"], False)
    headers = protected_headers(client)

    first = client.delete(f"/api/meetings/{meeting_id}", headers=headers)
    second = client.delete(f"/api/meetings/{meeting_id}", headers=headers)

    assert first.status_code == 200
    assert second.status_code == 404
