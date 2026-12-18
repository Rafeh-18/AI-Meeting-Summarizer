import logging
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path

from flask import current_app
from groq import Groq


logger = logging.getLogger(__name__)
DEFAULT_MAX_UPLOAD_BYTES = 24 * 1024 * 1024
DEFAULT_CHUNK_SECONDS = 600
DEFAULT_OVERLAP_SECONDS = 5.0
MIN_CHUNK_SECONDS = 30.0


class TranscriptionError(ValueError):
    """Safe, user-facing transcription failure without provider details."""


def _probe_audio_stream(file_path):
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries", "format=duration:stream=codec_name,sample_rate,channels",
                "-of", "json",
                str(file_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        payload = json.loads(result.stdout)
        streams = payload.get("streams") or []
        if not streams:
            raise ValueError("No audio stream found")
        stream = streams[0]
        duration = float((payload.get("format") or {}).get("duration", 0))
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid duration")
        return {
            "duration": duration,
            "codec": stream.get("codec_name"),
            "sample_rate": int(stream.get("sample_rate", 0)),
            "channels": int(stream.get("channels", 0)),
        }
    except FileNotFoundError as exc:
        raise TranscriptionError(
            "Audio processing is unavailable because FFprobe is not installed."
        ) from exc
    except (subprocess.CalledProcessError, ValueError, json.JSONDecodeError) as exc:
        stderr = getattr(exc, "stderr", "") or ""
        logger.warning(
            "FFprobe could not determine normalized audio duration",
            extra={"stderr": stderr.strip()[-2000:]},
        )
        raise TranscriptionError(
            "The normalized audio duration could not be determined."
        ) from exc


def _audio_duration_seconds(file_path):
    return _probe_audio_stream(file_path)["duration"]


def _run_ffmpeg(arguments):
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", *arguments]
    try:
        return subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise TranscriptionError(
            "Audio processing is unavailable because FFmpeg is not installed."
        ) from exc
    except subprocess.CalledProcessError as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        logger.warning(
            "FFmpeg rejected an audio file command=%s returncode=%s stdout=%s stderr=%s",
            subprocess.list2cmdline(command),
            exc.returncode,
            stdout,
            stderr,
            extra={
                "command": subprocess.list2cmdline(command),
                "returncode": exc.returncode,
                "stdout": stdout,
                "stderr": stderr,
            },
        )
        raise TranscriptionError(
            "The uploaded audio could not be decoded or converted."
        ) from exc


def _convert_to_wav(input_path, output_path):
    _run_ffmpeg(
        [
            "-y", "-i", str(input_path), "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(output_path),
        ]
    )


def _create_chunk(input_path, output_path, start_seconds, duration_seconds):
    _run_ffmpeg(
        [
            "-y", "-i", str(input_path), "-ss", f"{start_seconds:.3f}",
            "-t", f"{duration_seconds:.3f}", "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(output_path),
        ]
    )


def _validate_wav(path, expected_duration=None):
    if not Path(path).is_file() or Path(path).stat().st_size == 0:
        raise TranscriptionError("FFmpeg produced an empty audio chunk.")
    metadata = _probe_audio_stream(path)
    if (
        metadata["codec"] != "pcm_s16le"
        or metadata["sample_rate"] != 16000
        or metadata["channels"] != 1
    ):
        raise TranscriptionError("FFmpeg produced an incompatible audio chunk.")
    if expected_duration is not None and metadata["duration"] > expected_duration + 0.25:
        raise TranscriptionError("FFmpeg produced an audio chunk beyond its requested duration.")
    return metadata


def _chunk_ranges(duration_seconds, chunk_seconds, overlap_seconds):
    if (
        not math.isfinite(duration_seconds)
        or duration_seconds <= 0
        or not math.isfinite(chunk_seconds)
        or chunk_seconds <= 0
        or not math.isfinite(overlap_seconds)
        or overlap_seconds < 0
        or overlap_seconds >= chunk_seconds
    ):
        raise TranscriptionError("Transcription limits are configured incorrectly.")

    ranges = []
    logical_start = 0.0
    epsilon = 1e-6
    while logical_start < duration_seconds - epsilon:
        logical_end = min(duration_seconds, logical_start + chunk_seconds)
        chunk_start = max(0.0, logical_start - overlap_seconds)
        chunk_end = min(duration_seconds, logical_end + overlap_seconds)
        chunk_duration = chunk_end - chunk_start
        if not (
            0 <= chunk_start < chunk_end <= duration_seconds
            and chunk_duration > 0
        ):
            raise TranscriptionError("Invalid audio chunk boundaries were calculated.")
        ranges.append((chunk_start, chunk_end, chunk_duration))
        if logical_end <= logical_start:
            raise TranscriptionError("Audio chunk calculation made no progress.")
        logical_start = logical_end
    return ranges


def _normalise_text(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _merge_text(previous, current):
    previous = (previous or "").strip()
    current = (current or "").strip()
    if not previous:
        return current
    if not current:
        return previous

    previous_words = previous.split()
    current_words = current.split()
    max_overlap = min(len(previous_words), len(current_words), 30)
    for size in range(max_overlap, 1, -1):
        if _normalise_text(" ".join(previous_words[-size:])) == _normalise_text(
            " ".join(current_words[:size])
        ):
            return " ".join(previous_words + current_words[size:])
    return f"{previous} {current}"


def _response_segments(response, offset_seconds):
    segments = []
    for raw_segment in getattr(response, "segments", None) or []:
        if isinstance(raw_segment, dict):
            text = raw_segment.get("text", "")
            start = raw_segment.get("start", 0)
            end = raw_segment.get("end", start)
        else:
            text = getattr(raw_segment, "text", "")
            start = getattr(raw_segment, "start", 0)
            end = getattr(raw_segment, "end", start)
        if not isinstance(text, str) or not text.strip():
            continue
        segments.append(
            {
                "start": float(start or 0) + offset_seconds,
                "end": float(end or start or 0) + offset_seconds,
                "text": text.strip(),
            }
        )
    return segments


def _is_payload_too_large(error):
    status = getattr(error, "status_code", None)
    response = getattr(error, "response", None)
    return status == 413 or getattr(response, "status_code", None) == 413


def _transcribe_file(file_path, offset_seconds):
    client = Groq(api_key=current_app.config["GROQ_API_KEY"])
    try:
        with open(file_path, "rb") as audio_file:
            response = client.audio.transcriptions.create(
                model=current_app.config["GROQ_TRANSCRIPTION_MODEL"],
                file=audio_file,
                response_format="verbose_json",
                timestamp_granularities=["segment"],
            )
    except Exception as exc:
        if _is_payload_too_large(exc):
            raise TranscriptionError(
                "Groq rejected the audio chunk because it exceeds the configured upload limit."
            ) from exc
        logger.exception("Groq transcription request failed")
        raise TranscriptionError(
            "Audio transcription failed. Please try again."
        ) from exc

    text = getattr(response, "text", "")
    if not isinstance(text, str):
        raise TranscriptionError("Groq returned an invalid transcription response.")
    return {"text": text.strip(), "segments": _response_segments(response, offset_seconds)}


def _transcribe_audio_detailed(file_path):
    input_path = Path(file_path)
    if not input_path.is_file():
        raise TranscriptionError("The audio file could not be found.")

    max_bytes = int(current_app.config.get(
        "GROQ_TRANSCRIPTION_MAX_BYTES", DEFAULT_MAX_UPLOAD_BYTES
    ))
    target_chunk_seconds = float(current_app.config.get(
        "GROQ_TRANSCRIPTION_CHUNK_SECONDS", DEFAULT_CHUNK_SECONDS
    ))
    overlap_seconds = float(current_app.config.get(
        "GROQ_TRANSCRIPTION_OVERLAP_SECONDS", DEFAULT_OVERLAP_SECONDS
    ))
    if (
        max_bytes <= 0
        or target_chunk_seconds <= 0
        or not 0 <= overlap_seconds < target_chunk_seconds
    ):
        raise TranscriptionError("Transcription limits are configured incorrectly.")

    with tempfile.TemporaryDirectory(prefix="clario-transcription-") as temp_dir:
        normalized_path = Path(temp_dir) / "normalized.wav"
        _convert_to_wav(input_path, normalized_path)
        normalized_metadata = _validate_wav(normalized_path)

        duration_seconds = normalized_metadata["duration"]
        if duration_seconds <= 0:
            raise TranscriptionError("The audio duration could not be determined.")

        chunks = []
        if normalized_path.stat().st_size <= max_bytes:
            chunks.append((normalized_path, 0.0))
        else:
            chunk_seconds = min(target_chunk_seconds, duration_seconds)
            while not chunks:
                ranges = _chunk_ranges(
                    duration_seconds, chunk_seconds, overlap_seconds
                )
                oversized = False
                for chunk_number, (chunk_start, _, chunk_duration) in enumerate(ranges):
                    chunk_path = Path(temp_dir) / f"chunk-{chunk_number}.wav"
                    _create_chunk(
                        normalized_path, chunk_path, chunk_start, chunk_duration
                    )
                    _validate_wav(chunk_path, chunk_duration)
                    if chunk_path.stat().st_size > max_bytes:
                        oversized = True
                        break
                    chunks.append((chunk_path, chunk_start))

                if oversized:
                    chunks.clear()
                    if chunk_seconds <= MIN_CHUNK_SECONDS:
                        raise TranscriptionError(
                            "The audio cannot be split below the configured Groq upload limit."
                        )
                    chunk_seconds = max(MIN_CHUNK_SECONDS, chunk_seconds / 2)

        combined_text = ""
        combined_segments = []
        for index, (chunk_path, offset_seconds) in enumerate(chunks, start=1):
            try:
                result = _transcribe_file(chunk_path, offset_seconds)
            except TranscriptionError as exc:
                if str(exc).startswith("Groq rejected the audio chunk"):
                    raise
                logger.exception("Transcription chunk failed", extra={"chunk": index})
                raise TranscriptionError(
                    f"Transcription failed for audio chunk {index}."
                ) from None
            combined_text = _merge_text(combined_text, result["text"])
            combined_segments.extend(result["segments"])

        return {"text": combined_text, "segments": combined_segments}


def transcribe_audio_detailed(file_path):
    """Return text and offset-adjusted segments for internal callers/tests."""
    return _transcribe_audio_detailed(file_path)


def transcribe_audio(file_path):
    """Preserve the existing downstream contract by returning transcript text."""
    return _transcribe_audio_detailed(file_path)["text"]
