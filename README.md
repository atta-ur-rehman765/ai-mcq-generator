# AI Quiz & MCQ Generator

A role-based Flask application that generates source-grounded MCQs using the Gemini API.

## Features

- Instructor and student accounts with secure password hashing
- PDF, DOCX, and TXT document text extraction
- Pasted lecture material support
- Gemini-powered multiple-choice and True/False quiz generation with separate per-type counts, topic, and difficulty controls (1-50 questions total)
- Quiz assignment and availability
- Timed student attempts and automatic scoring
- Explanations and attempt history
- SQLite persistence and responsive UI

## Setup

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:GEMINI_API_KEY="your-key"
$env:GEMINI_MODEL="gemini-3.5-flash-lite"
flask --app app run --debug
```

Alternatively, copy `.env.example` to `.env`, replace `your_api_key_here` with your Gemini API key, and keep `.env` private.

Open `http://127.0.0.1:5000`.

## Gemini API

Get a Gemini API key from Google AI Studio and set `GEMINI_API_KEY`. The application never stores the key in the database or source files.

## Data and Evaluation

The system supports instructor-owned course materials and explicitly labels the source text used for generation. See `docs/DATASET_AND_EVALUATION.md`.

## Tests

```powershell
pytest -q
```
