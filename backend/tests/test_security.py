import errno
from io import BytesIO
import os
from pathlib import Path

import pytest
from flask import Flask
from werkzeug.datastructures import FileStorage

from app.config import Config
from app.config import _read_optional_int
from app.utils.security import (
    has_valid_signature,
    publish_upload,
    remove_owned_file,
    validate_upload,
)
from app.utils.security import AuthAttemptLimiter


@pytest.fixture
def security_app(tmp_path):
    app = Flask(__name__)
    app.config.update(
        UPLOAD_FOLDER=str(tmp_path / "uploads"),
        MAX_UPLOAD_BYTES=1024,
        ALLOWED_EXTENSIONS={"wav", "mp3"},
    )
    return app


def test_wav_signature_is_checked(tmp_path):
    valid = tmp_path / "valid.wav"
    valid.write_bytes(b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 20)
    invalid = tmp_path / "invalid.wav"
    invalid.write_bytes(b"not audio")

    assert has_valid_signature(str(valid), "wav")
    assert not has_valid_signature(str(invalid), "wav")


def test_upload_rejects_mismatched_content(security_app):
    upload = FileStorage(
        stream=BytesIO(b"not audio"), filename="meeting.wav", content_type="audio/wav"
    )
    with security_app.app_context():
        path, error = validate_upload(upload, user_id=7)

    assert path is None
    assert error == {"errors": {"file": "The uploaded file is malformed or unsupported."}}


def test_upload_is_server_named_and_size_limited(security_app):
    upload = FileStorage(
        stream=BytesIO(b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 20),
        filename="../../unsafe.wav",
        content_type="audio/wav",
    )
    with security_app.app_context():
        temporary_path, error = validate_upload(upload, user_id=7)
        path = publish_upload(temporary_path, user_id=7)

    assert error is None
    assert path is not None
    assert Path(path).parent == Path(security_app.config["UPLOAD_FOLDER"]) / "7"
    assert Path(path).name != "unsafe.wav"
    assert not list(Path(path).parent.glob("*.uploading"))


def test_upload_is_published_atomically_and_cleans_temporary_file(
    security_app, monkeypatch
):
    upload = FileStorage(
        stream=BytesIO(b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 20),
        filename="meeting.wav",
        content_type="audio/wav",
    )
    replacements = []
    real_link = os.link

    def record_link(source, destination):
        replacements.append((Path(source), Path(destination)))
        assert Path(source).parent == Path(destination).parent
        assert Path(source).exists()
        assert not Path(destination).exists()
        return real_link(source, destination)

    monkeypatch.setattr("app.utils.security.os.link", record_link)
    with security_app.app_context():
        temporary_path, error = validate_upload(upload, user_id=7)
        path = publish_upload(temporary_path, user_id=7)

    assert error is None
    assert path is not None
    assert len(replacements) == 1
    source, destination = replacements[0]
    assert source.suffix == ".uploading"
    assert destination == Path(path)
    assert destination.is_file()
    assert not list(destination.parent.glob("*.uploading"))


def test_publish_collision_never_overwrites_existing_audio(security_app, monkeypatch):
    upload = FileStorage(
        stream=BytesIO(b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 20),
        filename="meeting.wav",
        content_type="audio/wav",
    )
    with security_app.app_context():
        temporary_path, error = validate_upload(upload, user_id=7)
        user_dir = Path(security_app.config["UPLOAD_FOLDER"]) / "7"
        collision = user_dir / ("10" * 16 + ".wav")
        collision.write_bytes(b"existing audio")
        values = iter([b"\x10" * 16, b"\x20" * 16])
        monkeypatch.setattr("app.utils.security.os.urandom", lambda _: next(values))

        published_path = publish_upload(temporary_path, user_id=7)

    assert collision.read_bytes() == b"existing audio"
    assert Path(published_path).name == ("20" * 16 + ".wav")


def test_publish_fails_safely_when_no_overwrite_operation_is_unsupported(
    security_app, monkeypatch
):
    upload = FileStorage(
        stream=BytesIO(b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 20),
        filename="meeting.wav",
        content_type="audio/wav",
    )
    with security_app.app_context():
        temporary_path, error = validate_upload(upload, user_id=7)

        def unsupported_link(source, destination):
            raise OSError(errno.EXDEV, "cross-device link")

        monkeypatch.setattr("app.utils.security.os.link", unsupported_link)
        monkeypatch.setattr(
            "app.utils.security.os.replace",
            lambda source, destination: pytest.fail("overwrite fallback used"),
        )
        with pytest.raises(OSError, match="unsupported"):
            publish_upload(temporary_path, user_id=7)

        assert Path(temporary_path).is_file()
        remove_owned_file(temporary_path, security_app.config["UPLOAD_FOLDER"])


def test_publish_preserves_destination_when_temporary_cleanup_fails(
    security_app, monkeypatch, caplog
):
    content = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"audio data"
    upload = FileStorage(
        stream=BytesIO(content), filename="meeting.wav", content_type="audio/wav"
    )
    real_unlink = os.unlink

    with security_app.app_context():
        temporary_path, error = validate_upload(upload, user_id=7)

        def fail_temporary_unlink(path):
            if Path(path) == Path(temporary_path).resolve():
                raise OSError("simulated temporary cleanup failure")
            return real_unlink(path)

        monkeypatch.setattr("app.utils.security.os.unlink", fail_temporary_unlink)
        published_path = publish_upload(temporary_path, user_id=7)

    assert error is None
    assert Path(published_path).is_file()
    assert Path(published_path).read_bytes() == content
    assert Path(temporary_path).is_file()
    assert "Could not remove temporary upload after publication" in caplog.text
    monkeypatch.undo()
    real_unlink(temporary_path)


def test_invalid_upload_cleans_temporary_file_and_preserves_other_files(security_app):
    user_dir = Path(security_app.config["UPLOAD_FOLDER"]) / "7"
    user_dir.mkdir(parents=True)
    unrelated = user_dir / "existing.wav"
    unrelated.write_bytes(b"keep me")
    upload = FileStorage(
        stream=BytesIO(b"incomplete"),
        filename="meeting.wav",
        content_type="audio/wav",
    )

    with security_app.app_context():
        path, error = validate_upload(upload, user_id=7)

    assert path is None
    assert error == {"errors": {"file": "The uploaded file is malformed or unsupported."}}
    assert unrelated.read_bytes() == b"keep me"
    assert not list(user_dir.glob("*.uploading"))


def test_cleanup_failure_is_logged_without_exposing_path(security_app, monkeypatch, caplog):
    upload = FileStorage(
        stream=BytesIO(b"incomplete"),
        filename="meeting.wav",
        content_type="audio/wav",
    )
    real_unlink = Path.unlink

    def fail_unlink(self, *args, **kwargs):
        raise OSError("simulated cleanup failure")

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    with security_app.app_context():
        path, error = validate_upload(upload, user_id=7)

    assert path is None
    assert error is not None
    assert "Could not remove invalid upload cleanup" in caplog.text
    assert str(Path(security_app.config["UPLOAD_FOLDER"])) not in caplog.text
    monkeypatch.undo()
    for temporary_path in Path(security_app.config["UPLOAD_FOLDER"]).rglob("*.uploading"):
        real_unlink(temporary_path)


def test_upload_rejects_files_over_the_configured_limit(security_app):
    security_app.config["MAX_UPLOAD_BYTES"] = 8
    upload = FileStorage(
        stream=BytesIO(b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 20),
        filename="large.wav",
        content_type="audio/wav",
    )
    with security_app.app_context():
        path, error = validate_upload(upload, user_id=7)

    assert path is None
    assert error == {"errors": {"file": "The uploaded file is too large."}}


def test_file_deletion_is_confined_to_configured_root(security_app, tmp_path):
    managed = tmp_path / "uploads" / "7" / "file.wav"
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b"data")
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"data")

    with security_app.app_context():
        remove_owned_file(str(managed), security_app.config["UPLOAD_FOLDER"])
        remove_owned_file(str(outside), security_app.config["UPLOAD_FOLDER"])

    assert not managed.exists()
    assert outside.exists()


def test_production_config_rejects_missing_secrets(monkeypatch):
    monkeypatch.setattr(Config, "IS_PRODUCTION", True)
    monkeypatch.setattr(Config, "SECRET_KEY", None)
    monkeypatch.setattr(Config, "JWT_SECRET_KEY", None)
    monkeypatch.setattr(Config, "GROQ_API_KEY", None)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError):
        Config.validate()


def test_production_config_accepts_strong_secrets_and_https_origin(monkeypatch):
    monkeypatch.setattr(Config, "IS_PRODUCTION", True)
    monkeypatch.setattr(Config, "SECRET_KEY", "s" * 32)
    monkeypatch.setattr(Config, "JWT_SECRET_KEY", "j" * 32)
    monkeypatch.setattr(Config, "GROQ_API_KEY", "g" * 32)
    monkeypatch.setattr(Config, "JWT_COOKIE_SECURE", True)
    monkeypatch.setattr(Config, "JWT_COOKIE_SAMESITE", "None")
    monkeypatch.setattr(Config, "CORS_ORIGINS", ("https://app.example.com",))
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:password@host/db")

    Config.validate()


def test_processing_config_rejects_non_numeric_values(monkeypatch):
    monkeypatch.setenv("PROCESSING_STALE_TIMEOUT_SECONDS", "not-a-number")
    monkeypatch.setenv("MAX_PROCESSING_ATTEMPTS", "three")
    assert _read_optional_int("PROCESSING_STALE_TIMEOUT_SECONDS", 43200) is None
    assert _read_optional_int("MAX_PROCESSING_ATTEMPTS", 3) is None

    old_timeout = Config.PROCESSING_STALE_TIMEOUT_SECONDS
    old_attempts = Config.MAX_PROCESSING_ATTEMPTS
    Config.PROCESSING_STALE_TIMEOUT_SECONDS = None
    Config.MAX_PROCESSING_ATTEMPTS = None
    try:
        with pytest.raises(
            RuntimeError,
            match=(
                "PROCESSING_STALE_TIMEOUT_SECONDS must be an integer.*"
                "MAX_PROCESSING_ATTEMPTS must be an integer"
            ),
        ):
            Config.validate()
    finally:
        Config.PROCESSING_STALE_TIMEOUT_SECONDS = old_timeout
        Config.MAX_PROCESSING_ATTEMPTS = old_attempts


def test_auth_attempt_limiter_blocks_after_limit():
    limiter = AuthAttemptLimiter(limit=2, window_seconds=60)
    assert limiter.allowed("client")
    assert limiter.allowed("client")
    assert not limiter.allowed("client")
    limiter.clear("client")
    assert limiter.allowed("client")
