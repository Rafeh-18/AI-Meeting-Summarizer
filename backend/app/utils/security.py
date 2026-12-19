"""Small security helpers that do not require external infrastructure."""

from __future__ import annotations

import errno
import os
import tempfile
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

    # Save under a temporary server-generated name before inspecting bytes.
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    user_dir = (upload_dir / str(user_id)).resolve()
    if upload_dir not in user_dir.parents:
        return None, {"errors": {"file": "Invalid upload destination."}}
    temporary_path = None
    try:
        user_dir.mkdir(parents=True, exist_ok=True)
        temporary_fd, temporary_path = tempfile.mkstemp(
            prefix=f".{os.urandom(16).hex()}-",
            suffix=f".{extension}.uploading",
            dir=user_dir,
        )
        os.close(temporary_fd)
        file_storage.save(temporary_path)
    except OSError:
        remove_owned_file(temporary_path, str(upload_dir), context="upload temporary cleanup")
        return None, {"errors": {"file": "The uploaded file could not be stored."}}
    try:
        if Path(temporary_path).stat().st_size > current_app.config["MAX_UPLOAD_BYTES"]:
            remove_owned_file(temporary_path, str(upload_dir), context="oversized upload cleanup")
            return None, {"errors": {"file": "The uploaded file is too large."}}
        if not has_valid_signature(temporary_path, extension):
            remove_owned_file(temporary_path, str(upload_dir), context="invalid upload cleanup")
            return None, {"errors": {"file": "The uploaded file is malformed or unsupported."}}
        return temporary_path, None
    except OSError:
        remove_owned_file(temporary_path, str(upload_dir), context="upload validation cleanup")
        return None, {"errors": {"file": "The uploaded file could not be inspected."}}


def publish_upload(temporary_path: str, user_id: int) -> str:
    """Atomically publish a validated temporary upload without overwriting."""
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    user_dir = (upload_dir / str(user_id)).resolve()
    candidate = Path(temporary_path).resolve()
    if upload_dir not in user_dir.parents or user_dir not in candidate.parents:
        raise OSError("Invalid upload destination")
    if candidate.suffix != ".uploading" or not candidate.is_file():
        raise OSError("Invalid upload temporary file")

    extension = candidate.name.rsplit(".", 2)[-2].lower()
    if extension not in current_app.config["ALLOWED_EXTENSIONS"]:
        raise OSError("Invalid upload extension")

    for _ in range(10):
        final_path = user_dir / f"{os.urandom(16).hex()}.{extension}"
        try:
            # A hard link is an atomic same-filesystem create-if-absent
            # operation on the target Windows and POSIX filesystems. It makes
            # the complete temporary file visible without replacing a target.
            os.link(candidate, final_path)
        except FileExistsError:
            continue
        except OSError as exc:
            if exc.errno in {errno.EXDEV, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EPERM}:
                raise OSError(
                    "Atomic no-overwrite upload publication is unsupported"
                ) from exc
            raise OSError("Atomic upload publication failed") from exc

        try:
            os.unlink(candidate)
        except OSError:
            current_app.logger.exception(
                "Could not remove temporary upload after publication",
                extra={"user_id": user_id, "operation": "upload temporary cleanup"},
            )
        return str(final_path)
    raise OSError("Could not allocate a unique upload destination")


def remove_owned_file(path: str | None, root: str, *, context: str = "managed file") -> bool:
    if not path:
        return True
    try:
        candidate = Path(path).resolve()
        root_path = Path(root).resolve()
        if root_path not in candidate.parents:
            current_app.logger.warning(
                "Refused %s deletion outside configured root", context
            )
            return False
        if candidate.is_file():
            candidate.unlink()
        return True
    except OSError:
        current_app.logger.exception("Could not remove %s", context)
        return False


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
