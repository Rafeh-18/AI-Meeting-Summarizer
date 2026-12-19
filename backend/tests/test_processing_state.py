import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

from app.controllers import ai_controller
from app.extensions import db
from app.models.meeting import Meeting

from .conftest import register


def create_meeting(app, user_id, status="uploaded"):
    with app.app_context():
        meeting = Meeting(
            user_id=user_id,
            title="Processing test",
            status=status,
            file_path="/managed/audio.wav",
            transcript_text="old transcript" if status == "failed" else None,
            summary_text="old summary" if status == "failed" else None,
            key_points=["old point"] if status == "failed" else None,
            has_pdf=status == "failed",
        )
        db.session.add(meeting)
        db.session.commit()
        return meeting.id


def test_successful_processing_transitions_to_processed(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    monkeypatch.setattr(ai_controller, "transcribe_audio", lambda path: "Transcript")
    monkeypatch.setattr(
        ai_controller,
        "summarize_transcript",
        lambda transcript: {
            "summary": "Summary",
            "key_points": ["Point"],
            "decisions": [],
            "risks": [],
            "action_items": [],
        },
    )

    with app.app_context():
        result, error, status = ai_controller.process_meeting(user["id"], meeting_id)

    assert status == 200
    assert error is None
    assert result["status"] == "processed"
    with app.app_context():
        meeting = db.session.get(Meeting, meeting_id)
        assert meeting.processing_started_at is None
        assert meeting.processing_attempts == 1
        assert meeting.last_processing_error is None
        assert meeting.processing_error is None


def test_failed_processing_clears_stale_results_and_persists_failed_state(
    client, app, monkeypatch
):
    user = register(client)
    meeting_id = create_meeting(app, user["id"], status="failed")
    monkeypatch.setattr(
        ai_controller,
        "transcribe_audio",
        lambda path: (_ for _ in ()).throw(RuntimeError("provider detail")),
    )

    with app.app_context():
        result, error, status = ai_controller.process_meeting(user["id"], meeting_id)

    assert result is None
    assert status == 500
    assert error == {"error": "Processing failed. Please try again."}
    with app.app_context():
        meeting = db.session.get(Meeting, meeting_id)
        assert meeting.status == "failed"
        assert meeting.processing_attempts == 1
        assert meeting.processing_started_at is None
        assert meeting.last_processing_error == "Processing failed. Please try again."
        assert meeting.processing_error == "Processing failed. Please try again."
        assert meeting.transcript_text is None
        assert meeting.summary_text is None
        assert meeting.key_points is None
        assert meeting.has_pdf is False


def test_failed_meeting_can_retry_and_attempt_count_increments(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_meeting(app, user["id"], status="failed")
    calls = {"count": 0}

    def transcribe(path):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("temporary provider failure")
        return "Transcript"

    monkeypatch.setattr(ai_controller, "transcribe_audio", transcribe)
    monkeypatch.setattr(
        ai_controller,
        "summarize_transcript",
        lambda transcript: {
            "summary": "Recovered summary",
            "key_points": [],
            "decisions": [],
            "risks": [],
            "action_items": [],
        },
    )

    with app.app_context():
        _, _, first_status = ai_controller.process_meeting(user["id"], meeting_id)
        result, error, second_status = ai_controller.process_meeting(user["id"], meeting_id)

    assert first_status == 500
    assert second_status == 200
    assert error is None
    assert result["status"] == "processed"
    with app.app_context():
        meeting = db.session.get(Meeting, meeting_id)
        assert meeting.processing_attempts == 2
        assert meeting.last_processing_error is None


def test_atomic_claim_allows_only_one_worker(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])

    with app.app_context():
        first, first_error, first_status = ai_controller._claim_meeting(user["id"], meeting_id)
        second, second_error, second_status = ai_controller._claim_meeting(user["id"], meeting_id)

    assert first is not None
    assert first_error is None
    assert first_status == 200
    assert second is None
    assert second_status == 409
    assert second_error == {"error": "This meeting is already being processed."}


def test_processed_meeting_returns_deterministic_conflict(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_meeting(app, user["id"], status="processed")
    called = {"value": False}
    monkeypatch.setattr(
        ai_controller,
        "transcribe_audio",
        lambda path: called.__setitem__("value", True),
    )

    with app.app_context():
        result, error, status = ai_controller.process_meeting(user["id"], meeting_id)

    assert result is None
    assert status == 409
    assert error == {"error": "Meeting is already processed."}
    assert called["value"] is False


def test_processing_migration_upgrades_isolated_database(tmp_path):
    database_path = tmp_path / "processing-migration.db"
    environment = os.environ.copy()
    environment.update(
        {
            "DATABASE_URL": f"sqlite:///{database_path.as_posix()}",
            "AUTO_CREATE_SCHEMA": "false",
            "FLASK_ENV": "development",
            "GROQ_CHAT_MODEL": "llama-3.3-70b-versatile",
        }
    )
    backend_dir = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "flask", "--app", "run:app", "db", "upgrade"],
        cwd=backend_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    columns = {column["name"] for column in inspect(engine).get_columns("meetings")}
    assert {
        "processing_started_at",
        "processing_attempts",
        "last_processing_error",
    }.issubset(columns)
    engine.dispose()
