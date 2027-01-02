<div align="center">

# InterviewIQ

An interview practice web app that scores answers and runs each one through a four-layer, LLM-based intent analysis pipeline (MLIM).

[Live demo](https://interview-iq-umber.vercel.app) · [Source](https://github.com/yamini-nlp/InterviewIQ) · [Architecture](#architecture) · [Evaluation](#evaluation) · [Limitations](#limitations)

[![CI](https://github.com/yamini-nlp/InterviewIQ/actions/workflows/ci.yml/badge.svg)](https://github.com/yamini-nlp/InterviewIQ/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)
![Next.js 15](https://img.shields.io/badge/Next.js-15-000000)
[![Preprint](https://img.shields.io/badge/Preprint-TechRxiv-00629B)](https://doi.org/10.36227/techrxiv.177274129.99249714/v1)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)

</div>

## 🖼️ Screenshots

![Landing page](docs/screenshots/landing.png)

| Interview setup | Account and privacy settings |
|---|---|
| ![Interview setup](docs/screenshots/setup.png) | ![Settings](docs/screenshots/settings.png) |

## 💡 Motivation

A score for content alone does not say what a candidate meant. "I'm fairly confident" can be a real claim, a face-saving hedge or a request to be challenged. InterviewIQ is a prototype of the Multi-Layer Intent Modeling (MLIM) idea described in the author's preprint, [*Beyond Surface Affect: Why Sentiment Detection Alone is Insufficient for Intent Interpretation in Human–AI Communication*](https://doi.org/10.36227/techrxiv.177274129.99249714/v1) (TechRxiv, 2026; not peer reviewed). It applies the idea to interview practice. Its accuracy has **not** been evaluated against human-labelled data.

## ✨ Features

**Interview practice** (for candidates rehearsing for a role)
- Questions generated from a job role, job description and optional resume (by default 4 technical, 3 behavioral, 3 scenario).
- Resume upload: PDF, DOCX, ODT, RTF, text, HTML or a photo, up to 4 MB.
- **Practice mode:** a score (0–10), strengths, weaknesses, a model answer and suggestions after each answer.
- **Simulation mode:** short interviewer replies during the session, scoring at the end, and a follow-up question when intent is unclear.
- Typed or spoken answers with a 120-second timer, and an animated interviewer that reads questions with the browser's speech synthesis.

**Intent analysis** (for seeing how an answer may come across)
- Affect, speech act, goal state and intent for each answer, shown layer by layer as results arrive.
- A plain-language insights page with charts (answer mix, goal estimate, tone and energy by answer) and a queue of answers flagged for a second look.

**Session records** (for reviewing progress)
- Dashboard with score history, a final report and PDF export.
- Integrity signals: tab switch, window blur, paste, right-click, developer tools, inactivity, muted mic, and no face or multiple faces. The score weights them by type (a paste costs more than a blur; right-click and mute cost nothing). It is advisory.

**Account and privacy**
- Email and password sign-in, "sign out of all devices", data export as PDF, and account deletion.
- Sessions expire after 90 days; an hourly job removes their related records.

<a id="architecture"></a>
## 🏗️ Architecture

```mermaid
flowchart LR
    B["Browser: Next.js UI<br/>speech captions, face-api.js"]
    N["Next.js server<br/>auth routes, API proxy"]
    A["FastAPI backend"]
    G["Groq API<br/>text, speech and vision models"]
    M[("MongoDB")]
    R[("Redis<br/>rate limits")]
    B --> N --> A
    A --> G
    A --> M
    A --> R
    A -- "MLIM layers over SSE" --> N
```

Each answer goes through the four layers in sequence:

```mermaid
flowchart LR
    X["Answer"] --> ASL["ASL: affect"] --> PEL["PEL: pragmatics"] --> GSTL["GSTL: goal state"] --> IFL["IFL: intent"]
```

| Layer | Output | How it works |
|---|---|---|
| ASL (affect) | Sentiment, valence, arousal, masking flag | Word lexicon with negation and intensity handling, plus an LLM pass that can also see facial-expression and voice-pace values and reports its own masking confidence |
| PEL (pragmatics) | Speech acts, sarcasm, Gricean maxim violations | LLM pass with recent answers as context |
| GSTL (goal state) | Belief over five candidate goals, drift flag | LLM likelihoods, a Bayesian update over a fixed transition matrix, KL divergence for drift |
| IFL (intent) | One of eight intent labels, entropy, explanation | LLM distribution re-weighted by rules from PEL signals |

| Task | Model (set in code) |
|---|---|
| Question generation, scoring, report, interviewer replies, GSTL summary signals | `openai/gpt-oss-120b` |
| ASL, PEL, GSTL likelihoods, IFL, counterfactual, paraphrases | `openai/gpt-oss-20b` |
| Speech to text (English) | `whisper-large-v3` |
| Reading scanned or photographed resumes | `qwen/qwen3.8-27b` |

## 🔧 Engineering notes

- **Degrading on failure:** each MLIM layer has a fallback marked `model_available: false`. Those results are left out of the mutual-information comparison. A database outage returns an error instead of keeping data in memory.
- **Untrusted input:** candidate text is wrapped in delimiter tags with an instruction not to follow anything inside. This reduces prompt-injection risk but does not remove it.
- **Auth:** httpOnly cookies, bcrypt, refresh-token rotation with reuse detection (with a short grace period for concurrent requests), rate limits and a temporary login lockout. Sign-up and sign-in are limited per client IP when a trusted proxy setting provides one, and otherwise per email with a looser shared cap.
- **Voice:** live captions use the Web Speech API while audio is recorded. Whisper's transcript is preferred, and captions are the fallback. The Done button, a spoken "that's all" or "I'm done", and the timer share one finalize step.
- **Cost control:** per-user, per-minute limits and a daily quota on routes that call a model.
- **Observability:** JSON logs with request IDs, `/health`, `/ready`, and Prometheus-format `/metrics`.

<a id="evaluation"></a>
## 🧪 Evaluation

The repository contains **software tests, not a model evaluation**. Checked on 2 January 2027 at commit `ab2cd1a`:

| Check | Result |
|---|---|
| Backend tests (`pytest`, model calls mocked) | 84 passed |
| Backend lint (`ruff check .`) | Passed |
| Frontend type check (`tsc --noEmit`) and `next build` | Passed |

The tests cover the MLIM math and fallbacks, escalation rules, metrics, privacy routines, refresh tokens, sign-in rate limits and integrity scoring. There are no frontend tests. **Not measured:** intent-label accuracy, scoring quality or consistency, latency, cost, and usefulness to candidates.

## 🛠️ Tech stack

- **Frontend:** Next.js 15, React 19, TypeScript, Tailwind CSS, face-api.js
- **Backend:** FastAPI, Python 3.12, Motor (MongoDB), Redis, PyJWT, bcrypt, ReportLab
- **Models:** Groq API
- **Tooling:** pytest, Ruff, GitHub Actions, Docker Compose

## 📁 Project structure

```text
InterviewIQ/
├── backend/
│   ├── app/
│   │   ├── auth/          # sign-in and tokens
│   │   ├── routers/       # HTTP endpoints
│   │   ├── services/      # scoring, reports, PDF, privacy
│   │   │   └── mlim/      # the four layers and related analysis
│   │   ├── prompts/
│   │   └── core/          # rate limits, logging, metrics
│   └── tests/
├── frontend/
│   ├── app/               # pages and auth route handlers
│   ├── components/
│   ├── hooks/             # voice, camera, integrity, timer
│   └── lib/
├── docs/screenshots/
├── docker-compose.yml
└── LICENSE
```

## 🚀 Getting started

**Prerequisites:** a [Groq API key](https://console.groq.com/keys), and either Docker, or Python 3.12, Node.js 20.9 or later and a MongoDB instance. Redis is optional for a manual run.

```bash
git clone https://github.com/yamini-nlp/InterviewIQ.git
cd InterviewIQ
```

### With Docker Compose

```bash
cp .env.example .env                    # set GROQ_API_KEY and JWT_SECRET
cp .env.frontend.example .env.frontend
docker compose up --build
```

### Manually

Backend, in one terminal:

```bash
cp .env.example backend/.env
# In backend/.env set GROQ_API_KEY, JWT_SECRET,
# MONGODB_URL=mongodb://localhost:27017 and REDIS_URL=redis://localhost:6379
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Frontend, in a second terminal:

```bash
cd frontend
echo "NEXT_PUBLIC_API_URL=http://localhost:8000" > .env.local
npm ci
npm run dev
```

Open `http://localhost:3000`. To run the tests, from `backend/` with the virtual environment active:

```bash
pytest
ruff check .
```

### Main environment variables

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY`, `JWT_SECRET` | Required. The secret needs at least 32 characters |
| `MONGODB_URL`, `DB_NAME`, `REDIS_URL` | Data stores |
| `ENVIRONMENT` | `development` allows cookies over HTTP and enables `/docs` |
| `ALLOWED_ORIGINS`, `ALLOWED_HOSTS` | CORS and host allow-lists |
| `LLM_DAILY_QUOTA` | Model-backed requests per user per day (default 200) |
| `MLIM_CLARIFICATION_ENTROPY_THRESHOLD`, `MLIM_CONTEXT_HORIZON_K` | Pipeline sensitivity (defaults 1.5 and 5) |
| `PROXY_SHARED_SECRET` | Set on both services so the backend can rate-limit by real client IP |
| `NEXT_PUBLIC_API_URL` | Backend address used by the frontend |

See [`.env.example`](.env.example) for the rest. To make a user an admin, run `python -m app.make_admin <email>` from `backend/`.

## 🔌 API overview

Interactive docs are at `/docs` in development. All paths below start with `/api`; sign-in is required except for register, login, refresh, logout and the privacy policy summary.

| Prefix | Purpose |
|---|---|
| `/auth` | Register, log in, refresh, log out (one or all devices) |
| `/questions` | Generate questions, read a resume, transcribe audio |
| `/evaluate`, `/simulate` | Score an answer; get an interviewer reply |
| `/sessions`, `/reports` | Resume a session; create, view and export reports |
| `/mlim` | Streamed analysis, summaries, explanations, flagged answers, comparisons, fairness probe (admin) |
| `/integrity` | Record integrity events |
| `/privacy` | Export data, delete account, policy summary |

<a id="limitations"></a>
## ⚠️ Limitations

- **Not validated.** Intent, affect and goal labels are model estimates. Scores can differ between runs.
- **Hand-set parameters.** The goal transition matrix, rule weights and thresholds were not learned from data.
- **Slow and costly analysis.** One MLIM analysis makes six model calls in sequence, in addition to scoring.
- **Integrity checks are easy to bypass** and can misfire, since they run in the browser. They are not proctoring.
- **Facial expression and voice pace are weak signals** and should not be read as a person's emotional state.
- **Comparison metric.** The sentiment-only versus full-signal mutual information favors the full signal by construction, so it is not evidence that MLIM is better.
- **Fairness probe** only checks whether a label stays the same across paraphrases. It is not a bias audit.
- **No interface** for the mutual-information comparison, per-answer explanation or fairness probe; these are API only.
- **Third-party processing.** Answers, job descriptions, resume content and recorded audio are sent to Groq. Camera frames are analyzed in the browser; derived expression values are sent to the backend.
- **Browser and language.** Live captions depend on Web Speech API support, and server transcription is set to English.
- **Interviewer.** The on-screen interviewer is an animated still image, not a real person.

---

<div align="center">

Built by [Yamini G](https://github.com/yamini-nlp)

</div>
