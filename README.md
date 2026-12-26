# SalesLens — Real-Time Sales Call Intelligence

[![CI](https://github.com/garg-tejas/sales-lens/actions/workflows/ci.yml/badge.svg)](https://github.com/garg-tejas/sales-lens/actions/workflows/ci.yml)

Upload a sales call, stream transcription in real time, get AI-powered insights, and ask grounded questions over the transcript.

![Call review screen, showing the synthetic development fixture](docs/review-screen.png)

*The review screen with its built-in synthetic fixture (`/design-preview`).*

## Why it is interesting

- **Insights point at evidence.** Answer citations are checked word for word against the transcript. Speakers and timestamps come from the transcript, never from the model. An objection or action item that matches nothing in the call is marked "not found in transcript".
- **Retrieval is measured, not assumed.** On 244 human-annotated questions from QMSum, hybrid search with speaker labels lifts MRR from 0.620 to 0.670 and precision@5 from 0.334 to 0.383 over embeddings alone. Both 95% intervals exclude zero. [Method and full table](backend/eval/README.md#retrieval).
- **Long jobs survive the browser.** Processing runs in a background worker guarded by a Redis lease. Close the tab, reconnect from another one, or watch with a colleague: one job runs, and every viewer resumes at its own cursor.
- **It degrades instead of breaking.** No GPU, no diarization model or no LLM? The call is still transcribed, the page says what is missing, and keyword rules stand in for the LLM.
- **Call data is treated as private.** API key, short-lived per-call tickets, masked contact details in LLM prompts, and a delete that erases every copy.

## Architecture

```mermaid
flowchart LR
  UI[Next.js client] -->|upload| API[FastAPI]
  UI <-->|WebSocket: follow events| API
  API -->|claim lease, start job| JOB[Background worker]
  JOB --> W[faster-whisper] --> D[pyannote] --> R[LLM role mapping] --> I[LLM insights + metrics] --> X[FAISS index]
  JOB -->|words, segments, stages| RS[(Redis event log + lease)]
  RS --> API
  JOB --> PG[(PostgreSQL)]
  API -->|question| H[FAISS + BM25, rank fusion] --> L[LLM] --> V[Quote validation]
```

The original service map:

![Architecture Diagram](docs/architecture.png)

```
POST   /calls/upload          →  save audio, create DB record
WS     /calls/{id}/stream     →  transcribe → diarize → stream → analyze → insights
GET    /calls/{id}/insights   →  return computed analysis
POST   /calls/{id}/query      →  RAG Q&A against transcript
GET    /calls?q=              →  list all past calls, or search what was said
GET    /calls/{id}/audio      →  recording, with seeking
POST   /calls/{id}/retry      →  requeue a failed or interrupted call
POST   /calls/{id}/ticket     →  short-lived credential for the stream and audio URLs
DELETE /calls/{id}            →  erase audio, transcript, insights, index and cache
GET    /health, /ready        →  liveness, and database and Redis readiness
```

## Pipeline

1. **Transcription** — faster-whisper (medium, CUDA, beam=5, VAD filter). Words are published as each part of the recording is decoded. Without CUDA it runs on the CPU with int8.
2. **Diarization** — pyannote/speaker-diarization-community-1 (default). Its exclusive speaker track is aligned to word timestamps, so one sentence can be split between two speakers.
3. **Role identification** — LLM maps speaker labels to Agent/Customer. If it cannot, speakers are numbered instead of guessed, and the page says so
4. **Intelligence** — LLM detects objections, action items, topics, scoring. Output is schema-checked, tied to transcript segments, and the total score is computed in code from the model's four ratings.
5. **RAG indexing** — sentence-transformers embeddings + FAISS vector store, fused with BM25 at query time

## Core Features

- Audio upload (`.mp3`/`.wav`) with call session creation, content checks and a size limit
- Real-time transcript streaming over WebSocket with word-by-word updates
- Synchronized playback: select any segment, citation, objection or action item to jump there
- Post-call intelligence:
  - Objection detection with severity
  - Sentiment timeline
  - Action item extraction with priority
  - Call score (0–100) with multi-dimensional breakdown
  - Key topics and executive summary
- Coaching metrics computed without a model: talk share, pace, questions asked, longest monologue, and a heatmap of where objections cluster
- RAG-powered Q&A over transcript with timestamp citations, narrowed to the quoted segment and its speaker
- Speaker diarization with Agent/Customer role identification
- Persistent call history with searchable transcripts

## Engineering decisions

| Problem | Decision |
|---|---|
| A call takes minutes, but a socket can close at any time | The socket follows a Redis event log. The job belongs to a worker with a renewable lease. Renew and release run in Lua, so a stale worker cannot touch its successor's lease. |
| Two tabs or two API processes open the same new call | `SET NX` picks one owner. The others follow the same log. |
| A worker dies mid-call | The lease expires, viewers are told, and an explicit retry reprocesses the call. Transcript writes replace the old rows in one transaction, so a retry cannot duplicate them. |
| Redis forgets sessions after six hours | Saved reviews are rebuilt from PostgreSQL. |
| Browsers cannot send headers with a WebSocket or `<audio>` | An HMAC ticket opens one call for one hour. The API key never appears in a URL. |
| CORS does not protect WebSockets | The handshake checks `Origin` itself. |
| Embeddings miss product names and figures | BM25 and FAISS rankings are merged with reciprocal rank fusion, which needs no score calibration. |

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, Redis, PostgreSQL |
| STT | faster-whisper (medium, CUDA, float16) |
| Diarization | pyannote/speaker-diarization-community-1 (default) |
| Embeddings | sentence-transformers/all-MiniLM-L6-v2 |
| RAG | FAISS vector store + BM25 |
| LLM | HuggingFace Router (Qwen/9B via Together AI) |
| Frontend | Next.js 16, React 19, TypeScript |
| Package managers | `uv` (Python), `pnpm` (JS) |
| Testing | pytest, ruff, ESLint, GitHub Actions with PostgreSQL and Redis |
| Deployment | Render (backend), Vercel (frontend) |

## Local Setup

### 1) Infrastructure

```bash
docker compose -f infra/docker-compose.yml up -d
```

### 2) Backend

```bash
cd backend
cp .env.example .env
# Edit .env — set HF_TOKEN at minimum
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

OpenAPI docs at `http://localhost:8000/docs`

Diarization uses a gated model: accept its terms on [Hugging Face](https://huggingface.co/pyannote/speaker-diarization-community-1) with the account that owns the token. On a laptop without a GPU, set `WHISPER_MODEL_SIZE=base` for a faster first run.

### 3) Frontend

```bash
cd frontend
pnpm install
pnpm dev
```

Set `NEXT_PUBLIC_API_URL=http://localhost:8000` in `frontend/.env.local`.

### Tests

```bash
cd backend
uv sync --only-group ci    # no torch or model weights
uv run --no-sync pytest
```

105 backend tests cover the job lifecycle, access control, model contracts and evidence checks. CI runs them twice: on SQLite with an in-process Redis, and on PostgreSQL 16 with Redis 7 through the real migrations.

## Evaluation

| What | Data | Result |
|---|---|---|
| Transcript retrieval | QMSum test, 244 questions | MRR **0.670** vs 0.620 for embeddings only |
| Speaker diarization | 35 CALLHOME clips | DER **0.197** with community-1, 0.208 with 3.1 |

The [evaluation notes](backend/eval/README.md) have the full tables, confidence intervals and commands. The diarization gap is not statistically significant at 35 clips, and the notes say so.

## Configuration

For diarization benchmark runs and model selection history, see `backend/eval/README.md`.

### Backend (`.env`)

| Variable | Default | Description |
|---|---|---|
| `HF_TOKEN` | | HuggingFace token (required for diarization + LLM) |
| `WHISPER_MODEL_SIZE` | `medium` | Whisper model size |
| `USE_LLM_INTELLIGENCE` | `true` | Use LLM for objection/action/score analysis |
| `HF_MODEL_ANALYSIS` | `Qwen/Qwen3.5-9B:together` | Primary LLM. If the pinned provider fails, the router picks another |
| `HF_MODEL_QA` | `Qwen/Qwen3.5-9B:together` | Primary LLM for Q&A, and the fallback for analysis |
| `API_KEY` | | Protects every call endpoint. Required when `APP_ENV=production` |
| `ALLOWED_ORIGINS` | `http://localhost:3000` | Comma-separated frontend origins for CORS and WebSockets |
| `REDACT_PII` | `true` | Mask emails, phone and card numbers in LLM prompts and the search index |
| `MAX_UPLOAD_MB` | `200` | Upload size limit |
| `MAX_CONCURRENT_JOBS` | `1` | Calls processed at once per API process |

`backend/.env.example` lists the rest.

### Frontend (`.env.local`)

| Variable | Default | Description |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Backend URL |

If the backend has an `API_KEY`, the page asks for it and keeps it for the browser session. It is never part of the build.

## Project Structure

```
sales-lens/
├── backend/
│   ├── app/
│   │   ├── services/
│   │   │   ├── jobs.py            # Background jobs + lease handling
│   │   │   ├── models.py          # GPU model singleton cache
│   │   │   ├── transcription.py   # Whisper + pyannote pipeline
│   │   │   ├── intelligence.py    # LLM + rule-based analysis, grounding
│   │   │   ├── conversation_metrics.py  # Talk share, pace, heatmap
│   │   │   ├── rag.py             # FAISS RAG indexing & query
│   │   │   ├── retrieval.py       # BM25 + rank fusion
│   │   │   ├── transcript_evidence.py   # Chunking + quote validation
│   │   │   ├── privacy.py         # Contact detail masking
│   │   │   ├── uploads.py         # Upload validation + storage
│   │   │   ├── llm.py             # HuggingFace Router client
│   │   │   ├── orchestrator.py    # Insights, then search index
│   │   │   └── redis_state.py     # Event log, session state, lease
│   │   ├── main.py                # FastAPI app + routes
│   │   ├── security.py            # API key, tickets, origin check
│   │   ├── config.py              # Settings
│   │   ├── models.py              # SQLAlchemy ORM
│   │   └── schemas.py             # Pydantic schemas
│   ├── alembic/                   # Database migrations
│   ├── eval/                      # Retrieval, diarization, insight evals
│   ├── tests/
│   └── storage/                   # Uploads + FAISS indexes
├── frontend/
│   ├── app/                       # Next.js App Router pages
│   ├── components/                # Reusable UI components
│   └── lib/                       # API client + types
└── infra/                         # Docker Compose + Render config
```

## Deployment

- **Backend:** use `infra/render.yaml`, configure env vars (`DATABASE_URL`, `REDIS_URL`, `HF_TOKEN`, `ALLOWED_ORIGINS`). Migrations run at startup and an API key is generated. Requires GPU instance for `medium`-size speech models at useful speed; smaller models run on the CPU.
- **Frontend:** deploy `frontend/` on Vercel, set `NEXT_PUBLIC_API_URL` to backend URL.

## How this maps to real-world sales intelligence

- **Rep coaching:** talk/listen ratio and objection heatpoints identify coaching opportunities.
- **Pipeline hygiene:** action item extraction captures follow-up commitments automatically.
- **Revenue risk visibility:** objection detection and sentiment trend reveal deal friction early.
- **Enablement search:** RAG Q&A makes long calls instantly searchable for managers and reps.

## Transcript evidence contract

The model is asked for an answer and explicit `{chunk_id, quote}` references. A citation is shown only if its source was in the retrieved set and its quote occurs verbatim in that chunk; differences in whitespace are ignored. Speaker and time come from the segments that contain the quote. Unknown, paraphrased or invalid references are dropped and counted, and malformed answers are labelled unverified.

`source_matched` means the quote was said, not that it proves the answer. Quotations under 12 characters are rejected.

## Recorded-review workspace

The review screen places a searchable transcript beside its recorded analysis. Speaker tracks navigate the transcript and the recording, and the segment being played is highlighted. Answer citations jump to the segment they quote. The sentiment chart shows TextBlob polarity per segment.

A finished call replays from Redis, or from PostgreSQL once the cache has expired, without touching a model. Failed and interrupted attempts are never restarted automatically: the page offers a retry.

For credential-free UI inspection, run the frontend development server and open `/design-preview`. It renders the real review components with clearly labeled synthetic records, and returns 404 in production. The deployed app has a public `/sample` review with made-up data.

## Limits

- Audio is uploaded, not captured live. Words stream while the file is transcribed; speaker labels arrive after the diarization pass.
- Access control is one shared key per workspace. There are no user accounts yet.
- Masking covers structured emails, phone and card numbers, not names or numbers spoken as words. The stored transcript is not masked.
- Jobs run inside the API process. Restarting it interrupts them, and they need a retry.
- The quality of LLM insights on real calls has not been measured yet. `eval/insights_eval.py --backend llm` is the starting point.
