import os

import pytest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app import app, db, User, clean_text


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
