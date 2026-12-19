import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from app.controllers import ai_controller
from app.extensions import db
from app.models.chat_message import ChatMessage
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
        "processing_token",
    }.issubset(columns)
    downgrade = subprocess.run(
        [
            sys.executable,
            "-m",
            "flask",
            "--app",
            "run:app",
            "db",
            "downgrade",
            "0001_baseline",
        ],
        cwd=backend_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert downgrade.returncode == 0, downgrade.stderr
    downgraded_engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    downgraded_columns = {
        column["name"]
        for column in inspect(downgraded_engine).get_columns("meetings")
    }
    assert "processing_token" not in downgraded_columns
    downgraded_engine.dispose()
    engine.dispose()


def test_stale_processing_meeting_is_recovered(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        meeting, error, status = ai_controller._claim_meeting(user["id"], meeting_id)
        assert error is None and status == 200
        meeting.processing_started_at = datetime.utcnow() - timedelta(
            seconds=app.config["PROCESSING_STALE_TIMEOUT_SECONDS"] + 60
        )
        db.session.commit()

        result = ai_controller.recover_stale_meetings(now=datetime.utcnow())
        recovered = db.session.get(Meeting, meeting_id)

    assert result == {"examined": 1, "recovered": 1, "exhausted": 0}
    assert recovered.status == "failed"
    assert recovered.processing_token is None
    assert recovered.processing_started_at is None
    assert recovered.last_processing_error == ai_controller.SAFE_RECOVERY_ERROR


def test_recent_processing_meeting_is_not_recovered(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        meeting, error, status = ai_controller._claim_meeting(user["id"], meeting_id)
        assert error is None and status == 200
        result = ai_controller.recover_stale_meetings(now=datetime.utcnow())
        current = db.session.get(Meeting, meeting_id)

    assert result == {"examined": 0, "recovered": 0, "exhausted": 0}
    assert current.status == "processing"
    assert current.processing_token == meeting.processing_token


def test_active_six_hour_processing_is_not_recovered(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        meeting, error, status = ai_controller._claim_meeting(user["id"], meeting_id)
        assert error is None and status == 200
        meeting.duration_seconds = 6 * 60 * 60
        now = datetime.utcnow()
        meeting.processing_started_at = now - timedelta(
            seconds=app.config["PROCESSING_STALE_TIMEOUT_SECONDS"] - 60
        )
        db.session.commit()
        result = ai_controller.recover_stale_meetings(now=now)
        current = db.session.get(Meeting, meeting_id)

    assert result == {"examined": 0, "recovered": 0, "exhausted": 0}
    assert current.status == "processing"


def test_repeated_recovery_does_not_change_recovered_meeting(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        meeting, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        meeting.processing_started_at = datetime.utcnow() - timedelta(
            seconds=app.config["PROCESSING_STALE_TIMEOUT_SECONDS"] + 60
        )
        db.session.commit()
        first = ai_controller.recover_stale_meetings(now=datetime.utcnow())
        recovered = db.session.get(Meeting, meeting_id)
        original_error = recovered.last_processing_error
        second = ai_controller.recover_stale_meetings(now=datetime.utcnow())
        unchanged = db.session.get(Meeting, meeting_id)

    assert first["recovered"] == 1
    assert second == {"examined": 0, "recovered": 0, "exhausted": 0}
    assert unchanged.status == "failed"
    assert unchanged.last_processing_error == original_error


def test_retry_limit_is_enforced(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"], status="failed")
    with app.app_context():
        meeting = db.session.get(Meeting, meeting_id)
        meeting.processing_attempts = app.config["MAX_PROCESSING_ATTEMPTS"]
        db.session.commit()
        result, error, status = ai_controller.process_meeting(user["id"], meeting_id)
        current = db.session.get(Meeting, meeting_id)

    assert result is None
    assert status == 409
    assert error == {"error": ai_controller.SAFE_RETRY_EXHAUSTED_ERROR}
    assert current.status == "failed"
    assert current.processing_attempts == app.config["MAX_PROCESSING_ATTEMPTS"]


def test_processing_token_changes_on_retry(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        first, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        first_token = first.processing_token
        assert ai_controller._mark_processing_failed(
            user["id"], meeting_id, first_token
        ) == "failed"
        second, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)

    assert first_token
    assert second.processing_token
    assert second.processing_token != first_token


def test_old_worker_cannot_finalize_after_recovery(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        meeting, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        old_token = meeting.processing_token
        meeting.processing_started_at = datetime.utcnow() - timedelta(
            seconds=app.config["PROCESSING_STALE_TIMEOUT_SECONDS"] + 60
        )
        db.session.commit()
        ai_controller.recover_stale_meetings(now=datetime.utcnow())
        fenced = ai_controller._finalize_processing_success(
            user["id"],
            meeting_id,
            old_token,
            {"summary": "stale", "action_items": []},
            "stale transcript",
        )
        current = db.session.get(Meeting, meeting_id)

    assert fenced is False
    assert current.status == "failed"
    assert current.summary_text is None


def test_old_worker_cannot_mark_newer_attempt_failed(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        first, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        old_token = first.processing_token
        first.processing_started_at = datetime.utcnow() - timedelta(
            seconds=app.config["PROCESSING_STALE_TIMEOUT_SECONDS"] + 60
        )
        db.session.commit()
        ai_controller.recover_stale_meetings(now=datetime.utcnow())
        second, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        result = ai_controller._mark_processing_failed(
            user["id"], meeting_id, old_token
        )
        current = db.session.get(Meeting, meeting_id)

    assert result == "fenced"
    assert current.status == "processing"
    assert current.processing_token == second.processing_token


def test_correct_token_can_finalize_successfully(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        meeting, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        finalized = ai_controller._finalize_processing_success(
            user["id"],
            meeting_id,
            meeting.processing_token,
            {"summary": "summary", "key_points": [], "action_items": []},
            "transcript",
        )
        current = db.session.get(Meeting, meeting_id)

    assert finalized is True
    assert current.status == "processed"
    assert current.processing_token is None
    assert current.summary_text == "summary"


def test_correct_token_can_finalize_failure(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        meeting, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        result = ai_controller._mark_processing_failed(
            user["id"], meeting_id, meeting.processing_token
        )
        current = db.session.get(Meeting, meeting_id)

    assert result == "failed"
    assert current.status == "failed"
    assert current.processing_token is None


def test_recovery_preserves_chat_history(client, app):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        db.session.add(
            ChatMessage(
                meeting_id=meeting_id,
                user_id=user["id"],
                role="user",
                content="Keep this history",
            )
        )
        db.session.commit()
        meeting, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        meeting.processing_started_at = datetime.utcnow() - timedelta(
            seconds=app.config["PROCESSING_STALE_TIMEOUT_SECONDS"] + 60
        )
        db.session.commit()
        ai_controller.recover_stale_meetings(now=datetime.utcnow())
        messages = ChatMessage.query.filter_by(meeting_id=meeting_id).all()

    assert len(messages) == 1
    assert messages[0].content == "Keep this history"


def test_recovery_rolls_back_when_commit_fails(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_meeting(app, user["id"])
    with app.app_context():
        meeting, _, _ = ai_controller._claim_meeting(user["id"], meeting_id)
        meeting.processing_started_at = datetime.utcnow() - timedelta(
            seconds=app.config["PROCESSING_STALE_TIMEOUT_SECONDS"] + 60
        )
        db.session.commit()

        def fail_commit():
            raise RuntimeError("simulated recovery commit failure")

        monkeypatch.setattr(db.session, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="simulated recovery commit failure"):
            ai_controller.recover_stale_meetings(now=datetime.utcnow())
        monkeypatch.undo()
        current = db.session.get(Meeting, meeting_id)

    assert current.status == "processing"
    assert current.processing_token == meeting.processing_token
    assert current.processing_started_at is not None
