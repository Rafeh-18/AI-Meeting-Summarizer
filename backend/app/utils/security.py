"""Small security helpers that do not require external infrastructure."""

from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from pathlib import Path

from flask import current_app


MIME_TYPES = {
    "mp3": {"audio/mpeg", "audio/mp3", "application/octet-stream"},
    "wav": {"audio/wav", "audio/x-wav", "audio/wave", "application/octet-stream"},
    "m4a": {"audio/mp4", "audio/x-m4a", "application/octet-stream"},
    "mp4": {"video/mp4", "application/mp4", "application/octet-stream"},
    "mov": {"video/quicktime", "application/octet-stream"},
    "webm": {"audio/webm", "video/webm", "application/octet-stream"},
    "ogg": {"audio/ogg", "application/ogg", "application/octet-stream"},
}


def extension_for(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def has_valid_signature(path: str, extension: str) -> bool:
    """Check inexpensive container signatures before accepting an upload."""
    with open(path, "rb") as stream:
        header = stream.read(32)
    if extension == "mp3":
        return header.startswith(b"ID3") or (
            len(header) >= 2 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0
        )
    if extension == "wav":
        return header[:4] == b"RIFF" and header[8:12] == b"WAVE"
    if extension == "ogg":
        return header.startswith(b"OggS")
    if extension == "webm":
        return header.startswith(b"\x1A\x45\xDF\xA3")
    if extension in {"m4a", "mp4", "mov"}:
        return len(header) >= 12 and header[4:8] == b"ftyp"
    return False


def validate_upload(file_storage, user_id: int) -> tuple[str | None, dict | None]:
    if not file_storage or not file_storage.filename:
        return None, {"errors": {"file": "No file was provided."}}

    filename = file_storage.filename
    extension = extension_for(filename)
    if extension not in current_app.config["ALLOWED_EXTENSIONS"]:
        return None, {"errors": {"file": "Unsupported file type."}}

    content_type = (file_storage.content_type or "").lower()
    if content_type and content_type not in MIME_TYPES.get(extension, set()):
        return None, {"errors": {"file": "The file type does not match its extension."}}

    # Save under a random server-generated name before inspecting bytes.
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    user_dir = (upload_dir / str(user_id)).resolve()
    if upload_dir not in user_dir.parents:
        return None, {"errors": {"file": "Invalid upload destination."}}
    user_dir.mkdir(parents=True, exist_ok=True)
    stored_path = user_dir / f"{os.urandom(16).hex()}.{extension}"
    try:
        file_storage.save(stored_path)
    except OSError:
        stored_path.unlink(missing_ok=True)
        return None, {"errors": {"file": "The uploaded file could not be stored."}}
    try:
        if stored_path.stat().st_size > current_app.config["MAX_UPLOAD_BYTES"]:
            stored_path.unlink(missing_ok=True)
            return None, {"errors": {"file": "The uploaded file is too large."}}
        if not has_valid_signature(str(stored_path), extension):
            stored_path.unlink(missing_ok=True)
            return None, {"errors": {"file": "The uploaded file is malformed or unsupported."}}
        return str(stored_path), None
    except OSError:
        stored_path.unlink(missing_ok=True)
        return None, {"errors": {"file": "The uploaded file could not be inspected."}}


def remove_owned_file(path: str | None, root: str) -> None:
    if not path:
        return
    try:
        candidate = Path(path).resolve()
        root_path = Path(root).resolve()
        if root_path not in candidate.parents:
            current_app.logger.warning("Refused file deletion outside configured root")
            return
        if candidate.is_file():
            candidate.unlink()
    except OSError:
        current_app.logger.exception("Could not remove managed file")


class AuthAttemptLimiter:
    """Best-effort per-process throttle for login attempts."""

    def __init__(self, limit: int = 10, window_seconds: int = 300):
        self.limit = limit
        self.window_seconds = window_seconds
        self._attempts = defaultdict(deque)

    def allowed(self, key: str) -> bool:
        now = time.monotonic()
        attempts = self._attempts[key]
        while attempts and now - attempts[0] > self.window_seconds:
            attempts.popleft()
        if len(attempts) >= self.limit:
            return False
        attempts.append(now)
        return True

    def clear(self, key: str) -> None:
        self._attempts.pop(key, None)


auth_attempt_limiter = AuthAttemptLimiter()
