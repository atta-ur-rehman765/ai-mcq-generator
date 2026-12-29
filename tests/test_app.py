import io
import json
import os
import socket
import urllib.error

import pytest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

import app as quiz_app
from app import app, db, User, SourceMaterial, Quiz, Attempt, clean_text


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


def test_instructor_dashboard_shows_only_submissions_for_owned_quizzes(client):
    with app.app_context():
        instructor = User(name="Teacher", email="teacher@example.com", role="instructor")
        instructor.set_password("securepass")
        student = User(name="Aisha Student", email="aisha@example.com", role="student")
        student.set_password("securepass")
        lower_scoring_student = User(name="Bilal Student", email="bilal@example.com", role="student")
        lower_scoring_student.set_password("securepass")
        other_instructor = User(name="Other Teacher", email="other@example.com", role="instructor")
        other_instructor.set_password("securepass")
        db.session.add_all([instructor, student, lower_scoring_student, other_instructor])
        db.session.flush()

        quiz = Quiz(
            instructor_id=instructor.id,
            title="Biology Quiz",
            topic="Cells",
            difficulty="easy",
        )
        private_quiz = Quiz(
            instructor_id=other_instructor.id,
            title="Private Quiz",
            topic="History",
            difficulty="medium",
        )
        db.session.add_all([quiz, private_quiz])
        db.session.flush()
        db.session.add_all([
            Attempt(
                student_id=student.id,
                quiz_id=quiz.id,
                score=4,
                total=10,
                percentage=40.0,
                answers="{}",
            ),
            Attempt(
                student_id=student.id,
                quiz_id=quiz.id,
                score=7,
                total=10,
                percentage=70.0,
                answers="{}",
            ),
            Attempt(
                student_id=lower_scoring_student.id,
                quiz_id=quiz.id,
                score=3,
                total=10,
                percentage=30.0,
                answers="{}",
            ),
            Attempt(
                student_id=student.id,
                quiz_id=private_quiz.id,
                score=2,
                total=10,
                percentage=20.0,
                answers="{}",
            ),
        ])
        db.session.commit()

    client.post("/login", data={"email": "teacher@example.com", "password": "securepass"})
    response = client.get("/instructor")

    assert response.status_code == 200
    assert b"Aisha Student" in response.data
    assert b"Bilal Student" in response.data
    assert b"Biology Quiz" in response.data
    assert b"7/10" in response.data
    assert b"70.0%" in response.data
    assert b"View 2 attempts" in response.data
    assert b"4/10" in response.data
    assert b"Pass" in response.data
    assert b"Fail" in response.data
    assert response.data.index(b"Aisha Student") < response.data.index(b"Bilal Student")
    assert b"Private Quiz" not in response.data


def test_instructor_cannot_delete_quiz_with_student_submissions(client):
    with app.app_context():
        instructor = User(name="Teacher", email="teacher@example.com", role="instructor")
        instructor.set_password("securepass")
        student = User(name="Aisha Student", email="aisha@example.com", role="student")
        student.set_password("securepass")
        db.session.add_all([instructor, student])
        db.session.flush()
        quiz = Quiz(
            instructor_id=instructor.id,
            title="Biology Quiz",
            topic="Cells",
            difficulty="easy",
        )
        db.session.add(quiz)
        db.session.flush()
        quiz_id = quiz.id
        db.session.add(Attempt(
            student_id=student.id,
            quiz_id=quiz.id,
            score=7,
            total=10,
            percentage=70.0,
            answers="{}",
        ))
        db.session.commit()

    client.post("/login", data={"email": "teacher@example.com", "password": "securepass"})
    response = client.post(f"/quizzes/{quiz_id}/delete", follow_redirects=True)

    assert response.status_code == 200
    assert b"Unpublish it instead to preserve student results" in response.data
    with app.app_context():
        assert db.session.get(Quiz, quiz_id) is not None
        assert Attempt.query.filter_by(quiz_id=quiz_id).count() == 1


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


def test_gemini_503_retries_before_returning_questions(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    generated = {
        "questions": [{
            "question": "Plants use sunlight during photosynthesis.",
            "options": ["Sunlight", "Plastic", "Metal", "Sand"],
            "correct_answer": "Sunlight",
            "explanation": "The source supports this answer.",
        }]
    }
    response_body = json.dumps({
        "candidates": [{
            "content": {
                "parts": [{"text": json.dumps(generated)}],
            },
        }],
    }).encode("utf-8")
    calls = []
    delays = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return response_body

    def fake_urlopen(*_args, **_kwargs):
        calls.append(True)
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                "https://example.test", 503, "Overloaded", None, io.BytesIO(b"temporary")
            )
        return FakeResponse()

    monkeypatch.setattr(quiz_app.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(quiz_app.time, "sleep", delays.append)

    questions = quiz_app.generate_questions("Synthetic source material.", "photosynthesis", 1, "easy", "multiple_choice")

    assert len(questions) == 1
    assert len(calls) == 2
    assert delays == [1]


def test_true_false_generation_normalizes_options_and_answer(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    generated = {
        "questions": [{
            "question": "Plants use sunlight during photosynthesis.",
            "options": ["true", "false"],
            "correct_answer": "false",
            "explanation": "The source supports this statement.",
        }]
    }
    response_body = json.dumps({
        "candidates": [{
            "content": {
                "parts": [{"text": json.dumps(generated)}],
            },
        }],
    }).encode("utf-8")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return response_body

    monkeypatch.setattr(quiz_app.urllib.request, "urlopen", lambda *_args, **_kwargs: FakeResponse())

    questions = quiz_app.generate_questions("Synthetic source material.", "photosynthesis", 1, "easy", "true_false")

    assert questions[0]["options"] == ["True", "False"]
    assert questions[0]["correct_answer"] == "False"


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
            "question": f"What do plants use for photosynthesis? {index}",
            "options": ["Sunlight", "Plastic", "Metal", "Sand"],
            "correct_answer": "Sunlight",
            "explanation": "The source says plants use sunlight.",
        } for index in range(count)]

    monkeypatch.setattr(quiz_app, "generate_questions", fake_generate)
    form = {
        "material_id": str(material_id),
        "title": "Boundary Quiz",
        "topic": "Photosynthesis",
        "difficulty": "medium",
        "time_limit": "30",
    }

    response = client.post(
        "/quizzes/generate",
        data={**form, "multiple_choice_count": "51", "true_false_count": "0"},
        follow_redirects=True,
    )
    assert b"1-50 questions total" in response.data
    assert calls == []

    response = client.post(
        "/quizzes/generate",
        data={**form, "multiple_choice_count": "30", "true_false_count": "21"},
        follow_redirects=True,
    )
    assert b"1-50 questions total" in response.data
    assert calls == []

    response = client.post(
        "/quizzes/generate",
        data={**form, "multiple_choice_count": "50", "true_false_count": "0"},
        follow_redirects=True,
    )
    assert calls == [50]
    assert b"Boundary Quiz" in response.data
    assert b"Generated 50 multiple-choice and 0 True/False questions." in response.data


def test_instructor_can_generate_and_student_can_submit_true_false_quiz(client, monkeypatch):
    client.post(
        "/signup",
        data={"name": "Teacher", "email": "tf-teacher@example.com", "password": "securepass", "role": "instructor"},
    )
    client.post(
        "/materials/create",
        data={
            "title": "Photosynthesis",
            "text": "Plants use sunlight to convert water and carbon dioxide into glucose and oxygen. " * 2,
        },
    )
    dashboard_response = client.get("/instructor")
    assert b'name="multiple_choice_count"' in dashboard_response.data
    assert b'name="true_false_count"' in dashboard_response.data
    with app.app_context():
        material = SourceMaterial.query.filter_by(title="Photosynthesis").first()
        material_id = material.id

    calls = []

    def fake_generate(_source, _topic, _count, _difficulty, question_type):
        calls.append(question_type)
        return [{
            "question": "Plants use sunlight during photosynthesis.",
            "options": ["True", "False"],
            "correct_answer": "True",
            "explanation": "The source states that plants use sunlight.",
        }]

    monkeypatch.setattr(quiz_app, "generate_questions", fake_generate)
    response = client.post(
        "/quizzes/generate",
        data={
            "material_id": str(material_id),
            "title": "Photosynthesis True or False",
            "topic": "Photosynthesis",
            "difficulty": "easy",
            "multiple_choice_count": "0",
            "true_false_count": "1",
            "time_limit": "5",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Photosynthesis True or False" in response.data
    assert calls == ["true_false"]
    with app.app_context():
        quiz = Quiz.query.filter_by(title="Photosynthesis True or False").first()
        assert quiz is not None
        assert quiz.question_type == "true_false"
        question_id = quiz.questions[0].id
        quiz_id = quiz.id

    client.post(f"/quizzes/{quiz_id}/publish")
    client.get("/logout")
    client.post(
        "/signup",
        data={"name": "Student", "email": "tf-student@example.com", "password": "securepass", "role": "student"},
    )
    response = client.get(f"/quizzes/{quiz_id}/attempt")
    assert b"True" in response.data
    assert b"False" in response.data

    response = client.post(
        f"/quizzes/{quiz_id}/attempt",
        data={f"question_{question_id}": "True"},
    )
    assert response.status_code == 200
    assert b"1 out of 1 correct" in response.data


def test_instructor_can_generate_a_mixed_quiz_with_requested_counts(client, monkeypatch):
    client.post(
        "/signup",
        data={"name": "Teacher", "email": "mixed-teacher@example.com", "password": "securepass", "role": "instructor"},
    )
    client.post(
        "/materials/create",
        data={
            "title": "Photosynthesis",
            "text": "Plants use sunlight to convert water and carbon dioxide into glucose and oxygen. " * 2,
        },
    )
    with app.app_context():
        material = SourceMaterial.query.filter_by(title="Photosynthesis").first()
        material_id = material.id

    calls = []

    def fake_generate(_source, _topic, count, _difficulty, question_type):
        calls.append((question_type, count))
        if question_type == "true_false":
            return [{
                "question": "Plants use sunlight during photosynthesis.",
                "options": ["True", "False"],
                "correct_answer": "True",
                "explanation": "The source states that plants use sunlight.",
            }]
        return [{
            "question": f"What do plants use for photosynthesis? {index}",
            "options": ["Sunlight", "Plastic", "Metal", "Sand"],
            "correct_answer": "Sunlight",
            "explanation": "The source says plants use sunlight.",
        } for index in range(count)]

    monkeypatch.setattr(quiz_app, "generate_questions", fake_generate)
    response = client.post(
        "/quizzes/generate",
        data={
            "material_id": str(material_id),
            "title": "Mixed Photosynthesis Quiz",
            "topic": "Photosynthesis",
            "difficulty": "medium",
            "multiple_choice_count": "2",
            "true_false_count": "1",
            "time_limit": "15",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Generated 2 multiple-choice and 1 True/False questions." in response.data
    assert calls == [("multiple_choice", 2), ("true_false", 1)]
    with app.app_context():
        quiz = Quiz.query.filter_by(title="Mixed Photosynthesis Quiz").first()
        assert quiz is not None
        assert quiz.question_type == "mixed"
        assert len(quiz.questions) == 3
        assert [len(json.loads(question.options)) for question in quiz.questions] == [4, 4, 2]
