from io import BytesIO
import os
from pathlib import Path

from app.extensions import db
from app.models.meeting import Meeting

from .conftest import csrf, protected_headers, register


def test_registration_login_and_me(client):
    user = register(client)
    assert user["email"] == "user@example.com"
    assert client.get("/api/me").status_code == 200

    client.post("/api/logout", headers=protected_headers(client))
    response = client.post(
        "/api/login",
        json={"email": "user@example.com", "password": "Strong!123"},
    )
    assert response.status_code == 200
    assert response.get_json()["user"]["id"] == user["id"]


def test_refresh_and_logout_require_csrf(client):
    register(client)
    response = client.post("/api/refresh")
    assert response.status_code == 401

    response = client.post(
        "/api/refresh",
        headers={"X-CSRF-TOKEN": csrf(client, "csrf_refresh_token")},
    )
    assert response.status_code == 200

    assert client.post("/api/logout").status_code == 401
    assert client.post("/api/logout", headers=protected_headers(client)).status_code == 200
    assert client.get("/api/me").status_code == 401


def test_csrf_blocks_state_changes_but_allows_with_token(client):
    register(client)
    missing = client.post("/api/meetings", json={"title": "Blocked"})
    assert missing.status_code == 401
    assert missing.get_json() == {"error": "CSRF validation failed."}

    invalid = client.post(
        "/api/meetings",
        json={"title": "Blocked"},
        headers={"X-CSRF-TOKEN": "invalid-token"},
    )
    assert invalid.status_code == 401
    assert invalid.get_json() == {"error": "CSRF validation failed."}

    response = client.post(
        "/api/meetings", json={"title": "Allowed"}, headers=protected_headers(client)
    )
    assert response.status_code == 201


def test_cors_allows_configured_origin_and_rejects_unknown_origin(client):
    trusted = client.options(
        "/api/me",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert trusted.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    assert trusted.headers["Access-Control-Allow-Credentials"] == "true"

    untrusted = client.options(
        "/api/me",
        headers={
            "Origin": "https://attacker.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "Access-Control-Allow-Origin" not in untrusted.headers


def test_user_cannot_access_another_users_meeting(client, app):
    register(client, "owner@example.com")
    created = client.post(
        "/api/meetings", json={"title": "Private"}, headers=protected_headers(client)
    ).get_json()["meeting"]

    other = app.test_client()
    register(other, "other@example.com")
    assert other.get(f"/api/meetings/{created['id']}").status_code == 404
    assert other.delete(
        f"/api/meetings/{created['id']}", headers=protected_headers(other)
    ).status_code == 404


def valid_wav():
    return b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 20


def test_upload_rejects_malformed_oversized_and_invalid_mime(client, app):
    register(client)
    headers = protected_headers(client)

    malformed = client.post(
        "/api/meetings/upload",
        data={"file": (BytesIO(b"not audio"), "meeting.wav")},
        headers=headers,
    )
    assert malformed.status_code == 400

    invalid_mime = client.post(
        "/api/meetings/upload",
        data={"file": (BytesIO(valid_wav()), "meeting.wav", "text/plain")},
        headers=headers,
    )
    assert invalid_mime.status_code == 400

    app.config["MAX_UPLOAD_BYTES"] = 8
    oversized = client.post(
        "/api/meetings/upload",
        data={"file": (BytesIO(valid_wav()), "meeting.wav", "audio/wav")},
        headers=headers,
    )
    assert oversized.status_code == 400


def test_upload_persists_only_after_readable_duration_is_available(
    client, app, monkeypatch
):
    user = register(client)
    monkeypatch.setattr(
        "app.controllers.meetings_controller.get_duration_seconds", lambda path: 12
    )
    response = client.post(
        "/api/meetings/upload",
        data={"file": (BytesIO(valid_wav()), "meeting.wav", "audio/wav")},
        headers=protected_headers(client),
    )

    assert response.status_code == 201
    meeting = response.get_json()["meeting"]
    stored_path = Path(app.config["UPLOAD_FOLDER"]) / str(user["id"])
    files = list(stored_path.glob("*.wav"))
    assert len(files) == 1
    with app.app_context():
        persisted = Meeting.query.filter_by(id=meeting["id"]).one()
        assert Path(persisted.file_path) == files[0]
    assert not list(stored_path.glob("*.uploading"))


def test_upload_commits_when_temporary_cleanup_after_publication_fails(
    client, app, monkeypatch
):
    user = register(client)
    monkeypatch.setattr(
        "app.controllers.meetings_controller.get_duration_seconds", lambda path: 12
    )
    real_unlink = os.unlink

    def fail_temporary_unlink(path):
        if str(path).endswith(".uploading"):
            raise OSError("simulated temporary cleanup failure")
        return real_unlink(path)

    monkeypatch.setattr("app.utils.security.os.unlink", fail_temporary_unlink)
    response = client.post(
        "/api/meetings/upload",
        data={"file": (BytesIO(valid_wav()), "meeting.wav", "audio/wav")},
        headers=protected_headers(client),
    )

    assert response.status_code == 201
    stored_path = Path(app.config["UPLOAD_FOLDER"]) / str(user["id"])
    assert len(list(stored_path.glob("*.wav"))) == 1
    temporary_files = list(stored_path.glob("*.uploading"))
    assert len(temporary_files) == 1
    monkeypatch.undo()
    real_unlink(temporary_files[0])


def test_upload_rejects_duration_extraction_failure_and_cleans_file(client, app, monkeypatch):
    register(client)
    monkeypatch.setattr(
        "app.controllers.meetings_controller.get_duration_seconds", lambda path: None
    )
    response = client.post(
        "/api/meetings/upload",
        data={"file": (BytesIO(valid_wav()), "meeting.wav", "audio/wav")},
        headers=protected_headers(client),
    )

    assert response.status_code == 400
    assert response.get_json() == {
        "errors": {"file": "The uploaded audio could not be read."}
    }
    upload_dir = Path(app.config["UPLOAD_FOLDER"])
    assert not list(upload_dir.rglob("*.wav"))
    assert not list(upload_dir.rglob("*.uploading"))


def test_upload_commit_failure_rolls_back_and_cleans_published_file(
    client, app, monkeypatch
):
    register(client)
    monkeypatch.setattr(
        "app.controllers.meetings_controller.get_duration_seconds", lambda path: 12
    )

    def fail_commit():
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(db.session, "commit", fail_commit)
    response = client.post(
        "/api/meetings/upload",
        data={"file": (BytesIO(valid_wav()), "meeting.wav", "audio/wav")},
        headers=protected_headers(client),
    )

    assert response.status_code == 500
    upload_dir = Path(app.config["UPLOAD_FOLDER"])
    assert not list(upload_dir.rglob("*.wav"))
    assert not list(upload_dir.rglob("*.uploading"))


def test_delete_meeting_removes_audio_and_pdf(client, app):
    user = register(client)
    upload_dir = Path(app.config["UPLOAD_FOLDER"]) / str(user["id"])
    pdf_dir = Path(app.config["PDF_FOLDER"]) / str(user["id"])
    upload_dir.mkdir(parents=True)
    pdf_dir.mkdir(parents=True)
    audio = upload_dir / "audio.wav"
    audio.write_bytes(valid_wav())
    with app.app_context():
        meeting = Meeting(user_id=user["id"], title="To delete", file_path=str(audio))
        db.session.add(meeting)
        db.session.commit()
        pdf = pdf_dir / f"{meeting.id}.pdf"
        pdf.write_bytes(b"pdf")
        meeting_id = meeting.id

    response = client.delete(f"/api/meetings/{meeting_id}", headers=protected_headers(client))
    assert response.status_code == 200
    assert not audio.exists()
    assert not pdf.exists()
