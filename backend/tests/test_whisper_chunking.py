from pathlib import Path
from types import SimpleNamespace

import pytest

from ai import whisper


def response(text, segments):
    return SimpleNamespace(text=text, segments=segments)


def prepare_audio(monkeypatch, duration, normalized_size):
    monkeypatch.setattr(
        whisper,
        "_convert_to_wav",
        lambda input_path, output_path: output_path.write_bytes(
            b"x" * normalized_size
        ),
    )
    monkeypatch.setattr(
        whisper,
        "_validate_wav",
        lambda path, expected_duration=None: {
            "duration": duration,
            "codec": "pcm_s16le",
            "sample_rate": 16000,
            "channels": 1,
        },
    )


def test_ffprobe_is_used_for_normalized_duration(monkeypatch, tmp_path):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(
            stdout='{"format":{"duration":"605.25"},"streams":[{"codec_name":"pcm_s16le","sample_rate":"16000","channels":1}]}',
        )

    monkeypatch.setattr(whisper.subprocess, "run", fake_run)
    assert whisper._audio_duration_seconds(tmp_path / "normalized.flac") == 605.25
    assert calls[0][0][0] == "ffprobe"
    assert "format=duration:stream=codec_name,sample_rate,channels" in calls[0][0]


def test_small_audio_is_normalized_and_transcribed(app, client, monkeypatch, tmp_path):
    audio_path = tmp_path / "small.wav"
    audio_path.write_bytes(b"input")
    prepare_audio(monkeypatch, duration=10, normalized_size=8)

    calls = []

    def transcribe(path, offset):
        calls.append((Path(path), offset))
        return {"text": "Small meeting", "segments": [{"start": offset, "end": offset + 2, "text": "Small meeting"}]}

    monkeypatch.setattr(whisper, "_transcribe_file", transcribe)
    with app.app_context():
        result = whisper.transcribe_audio_detailed(str(audio_path))

    assert result["text"] == "Small meeting"
    assert len(calls) == 1
    assert calls[0][1] == 0
    assert not calls[0][0].exists()


def test_large_audio_is_split_with_overlap_and_offsets(app, monkeypatch, tmp_path):
    audio_path = tmp_path / "large.wav"
    audio_path.write_bytes(b"input")
    prepare_audio(monkeypatch, duration=605, normalized_size=20)
    app.config.update(
        GROQ_TRANSCRIPTION_MAX_BYTES=10,
        GROQ_TRANSCRIPTION_CHUNK_SECONDS=300,
        GROQ_TRANSCRIPTION_OVERLAP_SECONDS=5,
    )

    created_chunks = []

    def create_chunk(input_path, output_path, start, duration):
        created_chunks.append((start, duration))
        output_path.write_bytes(b"chunk")

    monkeypatch.setattr(whisper, "_create_chunk", create_chunk)
    responses = iter(
        [
            response("alpha beta gamma", [{"start": 0, "end": 1, "text": "segment-1"}]),
            response("beta gamma delta", [{"start": 0, "end": 1, "text": "segment-2"}]),
            response("gamma delta epsilon", [{"start": 0, "end": 1, "text": "segment-3"}]),
        ]
    )

    class FakeTranscriptions:
        def create(self, **kwargs):
            return next(responses)

    class FakeGroq:
        def __init__(self, **kwargs):
            self.audio = SimpleNamespace(transcriptions=FakeTranscriptions())

    monkeypatch.setattr(whisper, "Groq", FakeGroq)
    with app.app_context():
        result = whisper.transcribe_audio_detailed(str(audio_path))

    assert len(created_chunks) == 3
    assert created_chunks[1] == (295.0, 310.0)
    assert created_chunks[2] == (595.0, 10.0)
    assert result["text"] == "alpha beta gamma delta epsilon"
    assert [segment["start"] for segment in result["segments"]] == [0.0, 295.0, 595.0]


def test_chunk_ranges_cover_short_exact_and_final_partial_audio():
    assert whisper._chunk_ranges(120, 600, 5) == [(0.0, 120, 120.0)]
    assert whisper._chunk_ranges(600, 600, 5) == [(0.0, 600, 600.0)]
    assert whisper._chunk_ranges(605, 300, 5) == [
        (0.0, 305, 305.0),
        (295.0, 605, 310.0),
        (595.0, 605, 10.0),
    ]


@pytest.mark.parametrize(
    "duration, chunk_seconds, overlap_seconds",
    [(0, 600, 5), (-1, 600, 5), (float("nan"), 600, 5), (600, 0, 5), (600, 5, 5)],
)
def test_invalid_duration_or_chunk_calculations_are_rejected(
    duration, chunk_seconds, overlap_seconds
):
    with pytest.raises(whisper.TranscriptionError):
        whisper._chunk_ranges(duration, chunk_seconds, overlap_seconds)


def test_failed_chunk_returns_safe_error_and_cleans_temp_files(app, monkeypatch, tmp_path):
    audio_path = tmp_path / "failed.wav"
    audio_path.write_bytes(b"input")
    prepare_audio(monkeypatch, duration=25, normalized_size=20)
    app.config.update(
        GROQ_TRANSCRIPTION_MAX_BYTES=10,
        GROQ_TRANSCRIPTION_CHUNK_SECONDS=10,
        GROQ_TRANSCRIPTION_OVERLAP_SECONDS=2,
    )
    monkeypatch.setattr(
        whisper,
        "_create_chunk",
        lambda input_path, output_path, start, duration: output_path.write_bytes(b"chunk"),
    )
    paths = []

    def fail_on_second(path, offset):
        paths.append(Path(path).parent)
        if len(paths) == 2:
            raise whisper.TranscriptionError("provider detail must not escape")
        return {"text": "part", "segments": []}

    monkeypatch.setattr(whisper, "_transcribe_file", fail_on_second)
    with app.app_context():
        with pytest.raises(whisper.TranscriptionError, match="chunk 2") as error:
            whisper.transcribe_audio_detailed(str(audio_path))

    assert "provider detail" not in str(error.value)
    assert paths and all(not path.exists() for path in paths)


def test_groq_413_is_converted_to_safe_error(app, monkeypatch, tmp_path):
    audio_path = tmp_path / "too-large.wav"
    audio_path.write_bytes(b"input")
    prepare_audio(monkeypatch, duration=10, normalized_size=8)

    class Fake413(Exception):
        status_code = 413

    class FakeTranscriptions:
        def create(self, **kwargs):
            raise Fake413("request body details")

    class FakeGroq:
        def __init__(self, **kwargs):
            self.audio = SimpleNamespace(transcriptions=FakeTranscriptions())

    monkeypatch.setattr(whisper, "Groq", FakeGroq)
    with app.app_context():
        with pytest.raises(whisper.TranscriptionError, match="exceeds the configured") as error:
            whisper.transcribe_audio(str(audio_path))
    assert "request body details" not in str(error.value)
