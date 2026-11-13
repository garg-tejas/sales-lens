# SalesLens — Real-Time Sales Call Intelligence

The current processing path accepts uploaded recordings, completes transcription/diarization, and then streams transcript events. WebSocket delivery is not live microphone transcription. The Q&A path now requests explicit quoted sources and validates them before showing citations; implementation details and remaining limits are documented below.

Upload a sales call, stream transcription in real time, get AI-powered insights, and ask grounded questions over the transcript.

## Architecture

![Architecture Diagram](docs/architecture.png)

```
POST /calls/upload          →  save audio, create DB record
WS   /calls/{id}/stream     →  transcribe → diarize → stream → analyze → insights
GET  /calls/{id}/insights   →  return computed analysis
POST /calls/{id}/query      →  RAG Q&A against transcript
GET  /calls                 →  list all past calls
```

## Pipeline

1. **Transcription** — faster-whisper (medium, CUDA, beam=5, VAD filter)
2. **Diarization** — pyannote/speaker-diarization-community-1 (default)
3. **Role identification** — LLM maps speaker labels to Agent/Customer
4. **Intelligence** — LLM detects objections, action items, topics, scoring
5. **RAG indexing** — sentence-transformers embeddings + FAISS vector store

## Core Features

- Audio upload (`.mp3`/`.wav`) with call session creation
- Real-time transcript streaming over WebSocket with word-by-word updates
- Post-call intelligence:
  - Objection detection with severity
  - Sentiment timeline
  - Action item extraction with priority
  - Call score (0–100) with multi-dimensional breakdown
  - Key topics and executive summary
- RAG-powered Q&A over transcript with timestamp citations
- Speaker diarization with Agent/Customer role identification
- Persistent call history with searchable transcripts

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, Redis, PostgreSQL |
| STT | faster-whisper (medium, CUDA, float16) |
| Diarization | pyannote/speaker-diarization-community-1 (default) |
| Embeddings | sentence-transformers/all-MiniLM-L6-v2 |
| RAG | FAISS vector store |
| LLM | HuggingFace Router (Qwen/9B via Together AI) |
| Frontend | Next.js 16, React 19, TypeScript |
| Package managers | `uv` (Python), `pnpm` (JS) |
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

### 3) Frontend

```bash
cd frontend
pnpm install
pnpm dev
```

Set `NEXT_PUBLIC_API_URL=http://localhost:8000` in `frontend/.env.local`.

## Configuration

For diarization benchmark runs and model selection history, see `backend/eval/README.md`.

### Backend (`.env`)

| Variable | Default | Description |
|---|---|---|
| `HF_TOKEN` | | HuggingFace token (required for diarization + LLM) |
| `WHISPER_MODEL_SIZE` | `medium` | Whisper model size |
| `USE_LLM_INTELLIGENCE` | `true` | Use LLM for objection/action/score analysis |
| `HF_MODEL_ANALYSIS` | `Qwen/Qwen3.5-9B:together` | Primary LLM |
| `HF_MODEL_QA` | `Qwen/Qwen3.5-9B:together` | Fallback LLM for Q&A |

### Frontend (`.env.local`)

| Variable | Default | Description |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Backend URL |

## Project Structure

```
sales-lens/
├── backend/
│   ├── app/
│   │   ├── services/
│   │   │   ├── models.py          # GPU model singleton cache
│   │   │   ├── transcription.py   # Whisper + pyannote pipeline
│   │   │   ├── intelligence.py    # LLM + rule-based analysis
│   │   │   ├── rag.py             # FAISS RAG indexing & query
│   │   │   ├── llm.py             # HuggingFace Router client
│   │   │   ├── orchestrator.py    # Processing graph
│   │   │   └── redis_state.py     # WebSocket event caching
│   │   ├── main.py                # FastAPI app + routes
│   │   ├── config.py              # Settings
│   │   ├── models.py              # SQLAlchemy ORM
│   │   └── schemas.py             # Pydantic schemas
│   └── storage/                   # Uploads + FAISS indexes
├── frontend/
│   ├── app/                       # Next.js App Router pages
│   ├── components/                # Reusable UI components
│   └── lib/                       # API client + types
└── infra/                         # Docker Compose + Render config
```

## Deployment

- **Backend:** use `infra/render.yaml`, configure env vars (`DATABASE_URL`, `REDIS_URL`, `HF_TOKEN`). Requires GPU instance.
- **Frontend:** deploy `frontend/` on Vercel, set `NEXT_PUBLIC_API_URL` to backend URL.

## How this maps to real-world sales intelligence

- **Rep coaching:** talk/listen ratio and objection heatpoints identify coaching opportunities.
- **Pipeline hygiene:** action item extraction captures follow-up commitments automatically.
- **Revenue risk visibility:** objection detection and sentiment trend reveal deal friction early.
- **Enablement search:** RAG Q&A makes long calls instantly searchable for managers and reps.

## Transcript evidence contract

Q&A no longer attaches the first retrieved ranges as if they support every answer. The model is asked for an answer and explicit `{chunk_id, quote}` references. Source IDs must belong to the selected retrieval set and quote text must occur verbatim in that chunk. Timestamps are taken from the stored chunk, never from model-provided numbers. Unknown, paraphrased, or invalid references are omitted; plain/malformed output is explicitly unverified. The UI shows matched passages and their containing chunk interval.

`source_matched` means quote occurrence, not answer entailment or correctness. A chunk timestamp covers the containing passage, not word-aligned timing. Short quotations under 12 characters are rejected; changes in whitespace can cause otherwise useful citations to fail. No answer-quality improvement has been measured for this source change.

Chunk ranges now end at actual segment ends rather than the next segment's start. Cached index metadata must match current chunks before it is reused. Negative FAISS result IDs are rejected. Empty transcripts return without an embedding/model request. Existing indexes may be rebuilt on the next real query when their metadata differs; model execution remains held during this implementation.

Offline checks: run `python -m unittest discover -s tests -p 'test_*.py' -q` from `backend/`. All 18 source-evidence/replay tests pass. The frontend dependencies are now installed, and its Next.js 16.4.3 production build and TypeScript checks pass. Lint has one existing custom-font warning and no errors. Live Q&A/provider integration and audio inference were not executed.

## Recorded-review workspace

The review screen places a searchable transcript beside its recorded analysis. Speaker interval tracks navigate the available transcript; they do not play audio or represent the full recording duration. Answer citations can jump to an overlapping transcript segment. Sentiment timestamps are elapsed recording seconds, and the chart identifies its actual TextBlob polarity source.

An intact completed Redis record is replayed as a transcript snapshot followed by a completion event, including for a fresh browser with no cursor. The review path returns before file lookup, transcription, database initialization or the processing graph. Recorded processing/interrupted attempts are not automatically restarted. The frontend stops reconnecting on terminal events and keeps its sequence cursor within the mounted session instead of retaining a cursor without its transcript across reloads.

This is not a durable background-job system. Redis records expire after six hours; cache-missing reviews still need a persistent database replay path. The early processing-state write is not an atomic cross-worker lease, and interrupted attempts need explicit recovery rather than automatic duplicate computation. These remain follow-up work; no latency or model-quality improvement was measured.

For credential-free UI inspection, run the frontend development server and open `/design-preview`. It reuses the actual review components with clearly labeled synthetic records and disabled question/processing actions. The route returns 404 in production; fixture literals are also guarded inside the client preview. This checks presentation and local navigation, not live backend behavior.
