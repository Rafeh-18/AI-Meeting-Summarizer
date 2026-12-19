from types import SimpleNamespace

from app.extensions import db
from app.models.meeting import Meeting


def completion_response(content):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def test_summarizer_uses_groq_json_completion(app, monkeypatch):
    from ai import summarizer

    calls = {}

    class FakeCompletions:
        def create(self, **kwargs):
            calls.update(kwargs)
            return completion_response(
                '{"summary":"Summary","key_points":[],"decisions":[],"action_items":[],"risks":[]}'
            )

    class FakeGroq:
        def __init__(self, **kwargs):
            calls["client"] = kwargs
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(summarizer, "Groq", FakeGroq)
    with app.app_context():
        result = summarizer.summarize_transcript("A meeting transcript")

    assert result["summary"] == "Summary"
    assert calls["client"]["api_key"] == app.config["GROQ_API_KEY"]
    assert calls["model"] == app.config["GROQ_CHAT_MODEL"]
    assert calls["response_format"] == {"type": "json_object"}


def test_transcriber_uses_groq_whisper_and_preserves_text_contract(app, monkeypatch, tmp_path):
    from ai import whisper

    calls = {}

    class FakeTranscriptions:
        def create(self, **kwargs):
            calls.update(kwargs)
            return SimpleNamespace(text="Transcript text", segments=[{"start": 0.0}])

    class FakeGroq:
        def __init__(self, **kwargs):
            calls["client"] = kwargs
            self.audio = SimpleNamespace(transcriptions=FakeTranscriptions())

    audio_path = tmp_path / "meeting.wav"
    audio_path.write_bytes(b"audio")
    monkeypatch.setattr(
        whisper,
        "_convert_to_wav",
        lambda input_path, output_path: output_path.write_bytes(b"flac"),
    )
    monkeypatch.setattr(whisper, "_audio_duration_seconds", lambda path: 10.0)
    monkeypatch.setattr(
        whisper,
        "_validate_wav",
        lambda path, expected_duration=None: {
            "duration": 10.0,
            "codec": "pcm_s16le",
            "sample_rate": 16000,
            "channels": 1,
        },
    )
    monkeypatch.setattr(whisper, "Groq", FakeGroq)
    with app.app_context():
        result = whisper.transcribe_audio(str(audio_path))

    assert result == "Transcript text"
    assert calls["model"] == app.config["GROQ_TRANSCRIPTION_MODEL"]
    assert calls["response_format"] == "verbose_json"
    assert calls["timestamp_granularities"] == ["segment"]


def test_meeting_chat_uses_groq_and_keeps_response_contract(app, monkeypatch):
    from app.controllers import ai_controller

    class FakeKnowledgeBase:
        def __init__(self, embedder=None):
            self.embedder = embedder

        def build(self, transcript):
            return self

        def query(self, question, top_k=4):
            return ["Relevant transcript excerpt"]

    calls = {}

    class FakeCompletions:
        def create(self, **kwargs):
            calls.update(kwargs)
            return completion_response("Grounded answer")

    class FakeGroq:
        def __init__(self, **kwargs):
            calls["client"] = kwargs
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(ai_controller, "MeetingKnowledgeBase", FakeKnowledgeBase)
    monkeypatch.setattr(ai_controller, "get_embedder", lambda: object())
    monkeypatch.setattr(ai_controller, "Groq", FakeGroq)

    with app.app_context():
        meeting = Meeting(user_id=1, title="Chat test", transcript_text="Transcript")
        db.session.add(meeting)
        db.session.commit()
        result, error, status = ai_controller.chat_with_meeting(1, meeting.id, "What happened?")

    assert error is None
    assert status == 200
    assert result == {"answer": "Grounded answer", "sources": ["Relevant transcript excerpt"]}
    assert calls["model"] == app.config["GROQ_CHAT_MODEL"]
