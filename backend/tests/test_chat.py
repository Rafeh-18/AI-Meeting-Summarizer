from app.extensions import db
from app.models.meeting import Meeting

from .conftest import csrf, protected_headers, register


def create_processed_meeting(app, user_id):
    with app.app_context():
        meeting = Meeting(
            user_id=user_id,
            title="Processed meeting",
            status="processed",
            transcript_text="The team agreed to ship on Friday.",
            summary_text="The team agreed on a Friday release.",
            key_points=["Friday release"],
            decisions=["Ship on Friday"],
            action_items=[],
            risks=[],
        )
        db.session.add(meeting)
        db.session.commit()
        return meeting.id


def test_chat_history_and_send_preserve_frontend_contract(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])

    monkeypatch.setattr(
        "app.controllers.chat_controller.ask_about_meeting",
        lambda meeting, history, question: "The meeting agreed to ship on Friday.",
    )

    response = client.post(
        f"/api/meetings/{meeting_id}/chat",
        json={"message": "When will we ship?"},
        headers=protected_headers(client),
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["user_message"]["role"] == "user"
    assert payload["assistant_message"]["role"] == "assistant"

    history = client.get(f"/api/meetings/{meeting_id}/chat")
    assert history.status_code == 200
    assert [item["role"] for item in history.get_json()["messages"]] == [
        "user",
        "assistant",
    ]


def test_chat_requires_csrf_and_validates_message(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])
    monkeypatch.setattr(
        "app.controllers.chat_controller.ask_about_meeting", lambda *args: "Answer"
    )

    missing_csrf = client.post(
        f"/api/meetings/{meeting_id}/chat", json={"message": "Hello"}
    )
    assert missing_csrf.status_code == 401
    assert missing_csrf.get_json() == {"error": "CSRF validation failed."}

    empty = client.post(
        f"/api/meetings/{meeting_id}/chat",
        json={"message": "   "},
        headers=protected_headers(client),
    )
    assert empty.status_code == 400
    assert empty.get_json()["error"] == "Message cannot be empty."

    oversized = client.post(
        f"/api/meetings/{meeting_id}/chat",
        json={"message": "x" * 2001},
        headers=protected_headers(client),
    )
    assert oversized.status_code == 400
    assert oversized.get_json()["error"] == "Message is too long."


def test_chat_history_and_send_enforce_meeting_ownership(client, app):
    owner = register(client, "owner@example.com")
    meeting_id = create_processed_meeting(app, owner["id"])

    other = app.test_client()
    register(other, "other@example.com")

    history = other.get(f"/api/meetings/{meeting_id}/chat")
    assert history.status_code == 404

    response = other.post(
        f"/api/meetings/{meeting_id}/chat",
        json={"message": "Can I access this?"},
        headers={"X-CSRF-TOKEN": csrf(other)},
    )
    assert response.status_code == 404


def test_deleting_meeting_also_deletes_its_chat_history(client, app, monkeypatch):
    user = register(client)
    meeting_id = create_processed_meeting(app, user["id"])
    monkeypatch.setattr(
        "app.controllers.chat_controller.ask_about_meeting", lambda *args: "Answer"
    )

    sent = client.post(
        f"/api/meetings/{meeting_id}/chat",
        json={"message": "What was decided?"},
        headers=protected_headers(client),
    )
    assert sent.status_code == 200

    deleted = client.delete(
        f"/api/meetings/{meeting_id}", headers=protected_headers(client)
    )
    assert deleted.status_code == 200

    with app.app_context():
        assert db.session.query(Meeting).filter_by(id=meeting_id).first() is None
        from app.models.chat_message import ChatMessage

        assert (
            db.session.query(ChatMessage).filter_by(meeting_id=meeting_id).count() == 0
        )
