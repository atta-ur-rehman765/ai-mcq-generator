import json
import os
import re
import secrets
import socket
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path

import fitz
from docx import Document as DocxDocument
from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, jsonify, send_from_directory, url_for
from flask_login import LoginManager, UserMixin, current_user, login_required, login_user, logout_user
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
ALLOWED_EXTENSIONS = {"pdf", "docx", "txt"}
PASSING_PERCENTAGE = 50

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", secrets.token_hex(32))
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'instance' / 'quiz.db'}")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class SourceMaterial(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    instructor_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    source_type = db.Column(db.String(20), nullable=False)
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Quiz(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    instructor_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    topic = db.Column(db.String(150), nullable=False)
    difficulty = db.Column(db.String(20), nullable=False)
    question_type = db.Column(db.String(30), default="multiple_choice")
    time_limit = db.Column(db.Integer, default=30)
    is_published = db.Column(db.Boolean, default=False)
    source_material_id = db.Column(db.Integer, db.ForeignKey("source_material.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    questions = db.relationship("Question", backref="quiz", cascade="all, delete-orphan")


class Question(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    quiz_id = db.Column(db.Integer, db.ForeignKey("quiz.id"), nullable=False)
    text = db.Column(db.Text, nullable=False)
    options = db.Column(db.Text, nullable=False)
    correct_answer = db.Column(db.String(300), nullable=False)
    explanation = db.Column(db.Text, nullable=False)
    difficulty = db.Column(db.String(20), nullable=False)


class Attempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    quiz_id = db.Column(db.Integer, db.ForeignKey("quiz.id"), nullable=False)
    score = db.Column(db.Integer, nullable=False)
    total = db.Column(db.Integer, nullable=False)
    percentage = db.Column(db.Float, nullable=False)
    answers = db.Column(db.Text, nullable=False)
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow)
    quiz = db.relationship("Quiz")


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def clean_text(text):
    text = re.sub(r"\r\n?", "\n", text or "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_text(file, filename):
    extension = filename.rsplit(".", 1)[1].lower()
    if extension == "txt":
        return clean_text(file.read().decode("utf-8", errors="replace"))
    if extension == "pdf":
        with fitz.open(stream=file.read(), filetype="pdf") as document:
            if document.is_encrypted:
                raise ValueError("The PDF is encrypted and cannot be read.")
            text = "\n".join(page.get_text() for page in document)
        return clean_text(text)
    if extension == "docx":
        temp_path = UPLOAD_DIR / f"upload-{secrets.token_hex(8)}.docx"
        file.save(temp_path)
        try:
            document = DocxDocument(temp_path)
            text = "\n".join(paragraph.text for paragraph in document.paragraphs)
            text += "\n" + "\n".join(
                " | ".join(cell.text for cell in row.cells)
                for table in document.tables
                for row in table.rows
            )
            return clean_text(text)
        finally:
            temp_path.unlink(missing_ok=True)
    raise ValueError("Unsupported file type.")


def generate_questions(source_text, topic, count, difficulty, question_type):
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    if question_type == "true_false":
        options_example = '["True", "False"]'
        question_format = """For every question, options must be exactly ["True", "False"].
The correct_answer must be exactly "True" or "False"."""
    else:
        options_example = '["A", "B", "C", "D"]'
        question_format = """Each question must have exactly four distinct options.
The correct_answer must exactly match one options value."""
    prompt = f"""Generate exactly {count} {difficulty}-difficulty {question_type.replace('_', ' ')} questions.
Topic: {topic}
Use only the supplied source material. Do not invent facts.
Avoid duplicate questions and ambiguous or repeated options.
Return valid JSON only using this exact shape:
{{"questions":[{{"question":"...", "options":{options_example}, "correct_answer":"...", "explanation":"..."}}]}}
{question_format}
For every question, explain why it is correct using source-grounded information.
SOURCE MATERIAL:
{source_text[:12000]}
"""
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "maxOutputTokens": 8192,
        },
    }).encode("utf-8")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    request_obj = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request_obj, timeout=180) as response:
                response_data = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code == 503 and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            if exc.code == 401 or exc.code == 403:
                raise RuntimeError("Gemini rejected the API key. Check GEMINI_API_KEY.") from exc
            if exc.code == 429:
                raise RuntimeError("Gemini rate limit reached. Wait and try again.") from exc
            if exc.code == 503:
                raise RuntimeError(
                    "Gemini is temporarily overloaded. Please retry in a minute; your source material is saved."
                ) from exc
            raise RuntimeError(f"Gemini request failed (HTTP {exc.code}). {detail[:180]}") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, socket.gaierror):
                raise RuntimeError(
                    "Can't reach Gemini because this computer couldn't resolve Google's API address. "
                    "Check your internet connection, DNS, VPN, or firewall, then try again."
                ) from exc
            raise RuntimeError(
                "Couldn't connect to Gemini. Check your internet connection or firewall, then try again."
            ) from exc
        except TimeoutError as exc:
            raise RuntimeError("Gemini took too long to respond. Please try again.") from exc
    try:
        raw = response_data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(raw)
    except (KeyError, IndexError, json.JSONDecodeError) as exc:
        raise RuntimeError("Gemini returned an invalid response.") from exc

    questions = parsed.get("questions", [])
    cleaned = []
    seen = set()
    for item in questions:
        question = clean_text(item.get("question", ""))
        options = [clean_text(str(option)) for option in item.get("options", []) if clean_text(str(option))]
        answer = clean_text(item.get("correct_answer", ""))
        explanation = clean_text(item.get("explanation", ""))
        if question_type == "true_false":
            normalized_answer = answer.casefold()
            if normalized_answer not in {"true", "false"}:
                continue
            options = ["True", "False"]
            answer = normalized_answer.capitalize()
        elif len(options) != 4 or len(set(options)) != 4 or answer not in options:
            continue
        if not question:
            continue
        key = question.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({
            "question": question,
            "options": options,
            "correct_answer": answer,
            "explanation": explanation or "The answer is supported by the supplied source material.",
        })
    if len(cleaned) != count:
        raise RuntimeError(
            f"Gemini generated {len(cleaned)} valid questions, but {count} were requested. Please try again."
        )
    return cleaned[:count]


@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("instructor_dashboard" if current_user.role == "instructor" else "student_dashboard"))
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        name = clean_text(request.form.get("name", ""))
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "student")
        if not name or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            flash("Enter a valid name and email address.", "error")
        elif len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
        elif role not in {"instructor", "student"}:
            flash("Select a valid account role.", "error")
        elif User.query.filter_by(email=email).first():
            flash("An account with this email already exists.", "error")
        else:
            user = User(name=name, email=email, role=role)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            return redirect(url_for("instructor_dashboard" if role == "instructor" else "student_dashboard"))
    return render_template("signup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            flash("Invalid email or password.", "error")
        else:
            login_user(user)
            return redirect(url_for("instructor_dashboard" if user.role == "instructor" else "student_dashboard"))
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("index"))


@app.route("/instructor")
@login_required
def instructor_dashboard():
    if current_user.role != "instructor":
        abort(403)
    materials = SourceMaterial.query.filter_by(instructor_id=current_user.id).order_by(SourceMaterial.created_at.desc()).all()
    quizzes = Quiz.query.filter_by(instructor_id=current_user.id).order_by(Quiz.created_at.desc()).all()
    submissions = (
        db.session.query(Attempt, Quiz, User)
        .join(Quiz, Attempt.quiz_id == Quiz.id)
        .join(User, Attempt.student_id == User.id)
        .filter(Quiz.instructor_id == current_user.id)
        .order_by(Attempt.submitted_at.desc())
        .all()
    )
    grouped_submissions = {}
    for attempt, quiz, student in submissions:
        students = grouped_submissions.setdefault(quiz.id, {})
        result = students.setdefault(student.id, {"student": student, "attempts": []})
        result["attempts"].append(attempt)

    leaderboards = []
    for quiz in quizzes:
        students = list(grouped_submissions.get(quiz.id, {}).values())
        for result in students:
            result["attempts"].sort(key=lambda attempt: attempt.submitted_at, reverse=True)
            result["best_attempt"] = max(result["attempts"], key=lambda attempt: attempt.percentage)
        students.sort(key=lambda result: (
            -result["best_attempt"].percentage,
            result["student"].name.casefold(),
        ))
        rank = 0
        previous_percentage = None
        for index, result in enumerate(students, start=1):
            percentage = result["best_attempt"].percentage
            if percentage != previous_percentage:
                rank = index
                previous_percentage = percentage
            result["rank"] = rank
        leaderboards.append({"quiz": quiz, "students": students})

    return render_template(
        "instructor_dashboard.html",
        materials=materials,
        quizzes=quizzes,
        submissions=submissions,
        leaderboards=leaderboards,
        passing_percentage=PASSING_PERCENTAGE,
    )


@app.route("/student")
@login_required
def student_dashboard():
    if current_user.role != "student":
        abort(403)
    quizzes = Quiz.query.filter_by(is_published=True).order_by(Quiz.created_at.desc()).all()
    attempts = Attempt.query.filter_by(student_id=current_user.id).order_by(Attempt.submitted_at.desc()).all()
    return render_template("student_dashboard.html", quizzes=quizzes, attempts=attempts)


@app.route("/materials/create", methods=["POST"])
@login_required
def create_material():
    if current_user.role != "instructor":
        abort(403)
    title = clean_text(request.form.get("title", ""))
    pasted_text = clean_text(request.form.get("text", ""))
    file = request.files.get("file")
    source_type = "pasted"
    if file and file.filename:
        if not allowed_file(file.filename):
            flash("Only PDF, DOCX, and TXT files are supported.", "error")
            return redirect(url_for("instructor_dashboard"))
        try:
            pasted_text = extract_text(file, secure_filename(file.filename))
            source_type = secure_filename(file.filename).rsplit(".", 1)[1].lower()
        except Exception as exc:
            flash(str(exc), "error")
            return redirect(url_for("instructor_dashboard"))
    if not title or len(pasted_text) < 50:
        flash("Add a title and at least 50 characters of source material.", "error")
        return redirect(url_for("instructor_dashboard"))
    material = SourceMaterial(instructor_id=current_user.id, title=title, source_type=source_type, text=pasted_text)
    db.session.add(material)
    db.session.commit()
    flash("Source material saved.", "success")
    return redirect(url_for("instructor_dashboard"))


@app.route("/quizzes/generate", methods=["POST"])
@login_required
def generate_quiz():
    if current_user.role != "instructor":
        abort(403)
    material_id = request.form.get("material_id")
    material = db.session.get(SourceMaterial, int(material_id)) if material_id else None
    if not material or material.instructor_id != current_user.id:
        flash("Select one of your source materials.", "error")
        return redirect(url_for("instructor_dashboard"))
    title = clean_text(request.form.get("title", ""))
    topic = clean_text(request.form.get("topic", material.title))
    difficulty = request.form.get("difficulty", "medium")
    legacy_question_type = request.form.get("question_type", "multiple_choice")
    try:
        if "multiple_choice_count" in request.form or "true_false_count" in request.form:
            multiple_choice_count = int(request.form.get("multiple_choice_count", "0"))
            true_false_count = int(request.form.get("true_false_count", "0"))
        else:
            legacy_count = int(request.form.get("count", "5"))
            if legacy_question_type == "true_false":
                multiple_choice_count = 0
                true_false_count = legacy_count
            else:
                multiple_choice_count = legacy_count
                true_false_count = 0
        time_limit = int(request.form.get("time_limit", "30"))
    except ValueError:
        flash("Question counts and time limit must be numbers.", "error")
        return redirect(url_for("instructor_dashboard"))
    if difficulty not in {"easy", "medium", "hard"} or legacy_question_type not in {"multiple_choice", "true_false"}:
        flash("Choose a supported difficulty and question type.", "error")
        return redirect(url_for("instructor_dashboard"))
    total_count = multiple_choice_count + true_false_count
    if (
        not 0 <= multiple_choice_count <= 50
        or not 0 <= true_false_count <= 50
        or not 1 <= total_count <= 50
        or not 5 <= time_limit <= 180
    ):
        flash("Choose 0-50 of each type, 1-50 questions total, and a 5-180 minute time limit.", "error")
        return redirect(url_for("instructor_dashboard"))
    try:
        items = []
        if multiple_choice_count:
            items.extend(generate_questions(
                material.text, topic, multiple_choice_count, difficulty, "multiple_choice"
            ))
        if true_false_count:
            items.extend(generate_questions(
                material.text, topic, true_false_count, difficulty, "true_false"
            ))
    except (RuntimeError, TimeoutError, urllib.error.URLError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("instructor_dashboard"))

    question_type = (
        "mixed" if multiple_choice_count and true_false_count
        else "multiple_choice" if multiple_choice_count
        else "true_false"
    )
    quiz = Quiz(
        instructor_id=current_user.id,
        title=title or f"{topic} Quiz",
        topic=topic,
        difficulty=difficulty,
        question_type=question_type,
        time_limit=time_limit,
        source_material_id=material.id,
    )
    db.session.add(quiz)
    db.session.flush()
    for item in items:
        db.session.add(Question(
            quiz_id=quiz.id,
            text=item["question"],
            options=json.dumps(item["options"]),
            correct_answer=item["correct_answer"],
            explanation=item["explanation"],
            difficulty=difficulty,
        ))
    db.session.commit()
    flash(
        f"Generated {multiple_choice_count} multiple-choice and {true_false_count} True/False questions.",
        "success",
    )
    return redirect(url_for("quiz_detail", quiz_id=quiz.id))


@app.route("/quizzes/<int:quiz_id>")
@login_required
def quiz_detail(quiz_id):
    quiz = db.session.get(Quiz, quiz_id)
    if not quiz:
        abort(404)
    if current_user.role == "instructor" and quiz.instructor_id != current_user.id:
        abort(403)
    if current_user.role == "student" and not quiz.is_published:
        abort(403)
    questions = []
    for question in quiz.questions:
        questions.append({
            "id": question.id,
            "text": question.text,
            "options": json.loads(question.options),
            "correct_answer": question.correct_answer,
            "explanation": question.explanation,
        })
    return render_template("quiz_detail.html", quiz=quiz, questions=questions)


@app.route("/quizzes/<int:quiz_id>/publish", methods=["POST"])
@login_required
def publish_quiz(quiz_id):
    quiz = db.session.get(Quiz, quiz_id)
    if not quiz or quiz.instructor_id != current_user.id or current_user.role != "instructor":
        abort(403)
    quiz.is_published = not quiz.is_published
    db.session.commit()
    flash("Quiz published." if quiz.is_published else "Quiz unpublished.", "success")
    return redirect(url_for("quiz_detail", quiz_id=quiz.id))


@app.route("/quizzes/<int:quiz_id>/attempt", methods=["GET", "POST"])
@login_required
def attempt_quiz(quiz_id):
    quiz = db.session.get(Quiz, quiz_id)
    if not quiz or not quiz.is_published or current_user.role != "student":
        abort(403)
    if request.method == "POST":
        score = 0
        answers = {}
        details = []
        for question in quiz.questions:
            selected = request.form.get(f"question_{question.id}", "")
            answers[str(question.id)] = selected
            if selected == question.correct_answer:
                score += 1
            details.append({
                "id": question.id,
                "text": question.text,
                "options": json.loads(question.options),
                "selected": selected,
                "correct_answer": question.correct_answer,
                "explanation": question.explanation,
                "is_correct": selected == question.correct_answer,
            })
        total = len(quiz.questions)
        percentage = round((score / total * 100), 1) if total else 0
        attempt = Attempt(
            student_id=current_user.id,
            quiz_id=quiz.id,
            score=score,
            total=total,
            percentage=percentage,
            answers=json.dumps(answers),
        )
        db.session.add(attempt)
        db.session.commit()
        return render_template("results.html", quiz=quiz, score=score, total=total, percentage=percentage, details=details)
    questions = [{"id": q.id, "text": q.text, "options": json.loads(q.options)} for q in quiz.questions]
    return render_template("attempt.html", quiz=quiz, questions=questions)


@app.route("/attempts")
@login_required
def attempts():
    if current_user.role != "student":
        abort(403)
    history = Attempt.query.filter_by(student_id=current_user.id).order_by(Attempt.submitted_at.desc()).all()
    return render_template("attempts.html", attempts=history)


@app.route("/materials/<int:material_id>/delete", methods=["POST"])
@login_required
def delete_material(material_id):
    if current_user.role != "instructor":
        abort(403)
    material = db.session.get(SourceMaterial, material_id)
    if not material or material.instructor_id != current_user.id:
        abort(404)
    linked_quizzes = Quiz.query.filter_by(source_material_id=material.id).all()
    if linked_quizzes:
        flash("Unlink or delete quizzes created from this source before deleting it.", "error")
        return redirect(url_for("instructor_dashboard"))
    db.session.delete(material)
    db.session.commit()
    flash("Source material deleted.", "success")
    return redirect(url_for("instructor_dashboard"))


@app.route("/quizzes/<int:quiz_id>/delete", methods=["POST"])
@login_required
def delete_quiz(quiz_id):
    quiz = db.session.get(Quiz, quiz_id)
    if not quiz or quiz.instructor_id != current_user.id or current_user.role != "instructor":
        abort(403)
    if Attempt.query.filter_by(quiz_id=quiz.id).first():
        flash("This quiz has student submissions. Unpublish it instead to preserve student results.", "error")
        return redirect(url_for("instructor_dashboard"))
    db.session.delete(quiz)
    db.session.commit()
    flash("Quiz deleted.", "success")
    return redirect(url_for("instructor_dashboard"))


@app.errorhandler(413)
def file_too_large(_error):
    flash("The uploaded file is too large. Use a file smaller than 15 MB.", "error")
    return redirect(request.referrer or url_for("index"))


with app.app_context():
    (BASE_DIR / "instance").mkdir(exist_ok=True)
    db.create_all()


if __name__ == "__main__":
    app.run(debug=True)
