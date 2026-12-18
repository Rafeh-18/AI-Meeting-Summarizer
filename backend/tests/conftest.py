import sys
from pathlib import Path

import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@pytest.fixture
def app(tmp_path, monkeypatch):
    from app import create_app
    from app.config import Config
    from app.extensions import db

    monkeypatch.setattr(Config, "SQLALCHEMY_DATABASE_URI", "sqlite://")
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(Config, "PDF_FOLDER", str(tmp_path / "reports"))
    app = create_app()
    app.config.update(TESTING=True, JWT_COOKIE_SECURE=False, JWT_COOKIE_SAMESITE="Lax")
    with app.app_context():
        db.drop_all()
        db.create_all()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client, name="csrf_access_token"):
    cookie = client.get_cookie(name)
    return cookie.value if cookie else ""


def register(client, email="user@example.com"):
    response = client.post(
        "/api/register",
        json={"full_name": "Test User", "email": email, "password": "Strong!123"},
    )
    assert response.status_code == 201
    return response.get_json()["user"]


def protected_headers(client):
    return {"X-CSRF-TOKEN": csrf(client)}
