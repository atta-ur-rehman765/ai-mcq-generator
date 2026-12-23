import os
import socket
import urllib.error

import pytest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

import app as quiz_app
from app import app, db, User, SourceMaterial, clean_text


@pytest.fixture
def client():
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:", WTF_CSRF_ENABLED=False)
    with app.app_context():
        db.drop_all()
        db.create_all()
        yield app.test_client()
        db.session.remove()
        db.drop_all()


def test_signup_login_and_password_hashing(client):
    response = client.post("/signup", data={"name": "Ali Student", "email": "ali@example.com", "password": "securepass", "role": "student"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        user = User.query.filter_by(email="ali@example.com").first()
        assert user is not None
        assert user.password_hash != "securepass"


def test_protected_instructor_route(client):
    response = client.post("/signup", data={"name": "Sam Teacher", "email": "sam@example.com", "password": "securepass", "role": "instructor"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Instructor workspace" in response.data


def test_duplicate_email(client):
    client.post("/signup", data={"name": "One", "email": "same@example.com", "password": "securepass", "role": "student"})
    response = client.post("/signup", data={"name": "Two", "email": "same@example.com", "password": "securepass", "role": "student"})
    assert b"already exists" in response.data


def test_clean_text():
    assert clean_text("  hello \r\n\r\n world  ") == "hello\n\nworld"


def test_instructor_can_save_and_delete_source(client):
    client.post("/signup", data={"name": "Teacher", "email": "teacher@example.com", "password": "securepass", "role": "instructor"})
    response = client.post(
        "/materials/create",
        data={"title": "Chapter 1", "text": "Photosynthesis converts light energy into chemical energy stored in glucose. " * 2},
        follow_redirects=True,
    )
    assert b"Source material saved" in response.data
    with app.app_context():
        material = SourceMaterial.query.filter_by(title="Chapter 1").first()
        assert material is not None
        material_id = material.id
    response = client.post(f"/materials/{material_id}/delete", follow_redirects=True)
    assert b"Source material deleted" in response.data


def test_gemini_dns_failure_has_actionable_message(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    def fail_to_resolve(*_args, **_kwargs):
        raise urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))

    monkeypatch.setattr(quiz_app.urllib.request, "urlopen", fail_to_resolve)

    with pytest.raises(RuntimeError, match="Check your internet connection, DNS, VPN, or firewall"):
        quiz_app.generate_questions("A sufficiently long synthetic source.", "test", 1, "easy", "multiple_choice")


def test_quiz_generation_allows_50_and_rejects_51(client, monkeypatch):
    client.post(
        "/signup",
        data={"name": "Teacher", "email": "limit@example.com", "password": "securepass", "role": "instructor"},
    )
    client.post(
        "/materials/create",
        data={
            "title": "Boundary Source",
            "text": "Plants use sunlight to convert water and carbon dioxide into glucose and oxygen. " * 2,
        },
    )
    with app.app_context():
        material = SourceMaterial.query.filter_by(title="Boundary Source").first()
        material_id = material.id

    calls = []

    def fake_generate(_source, _topic, count, _difficulty, _question_type):
        calls.append(count)
        return [{
            "question": "What do plants use for photosynthesis?",
            "options": ["Sunlight", "Plastic", "Metal", "Sand"],
            "correct_answer": "Sunlight",
            "explanation": "The source says plants use sunlight.",
        }]

    monkeypatch.setattr(quiz_app, "generate_questions", fake_generate)
    form = {
        "material_id": str(material_id),
        "title": "Boundary Quiz",
        "topic": "Photosynthesis",
        "difficulty": "medium",
        "question_type": "multiple_choice",
        "time_limit": "30",
    }

    response = client.post(
        "/quizzes/generate",
        data={**form, "count": "51"},
        follow_redirects=True,
    )
    assert b"Use 1-50 questions" in response.data
    assert calls == []

    response = client.post(
        "/quizzes/generate",
        data={**form, "count": "50"},
        follow_redirects=True,
    )
    assert calls == [50]
    assert b"Boundary Quiz" in response.data
