# Backend tests

From `backend/`:

```sh
uv sync --only-group ci     # light install: no torch, Whisper or pyannote
uv run --no-sync pytest
```

Speech, embedding and LLM models are always stubbed, so no test needs a GPU, a token or the network. By default the suite uses SQLite and an in-process Redis. Point it at real servers to run the same tests through the Alembic migrations, as CI does:

```sh
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/saleslens_test \
TEST_REDIS_URL=redis://localhost:6379/1 uv run --no-sync pytest
```

Use a scratch database and Redis index: both are emptied before every test.

| File | Covers |
|---|---|
| `test_processing.py` | Jobs that outlive the socket, shared viewers, cursors, failure and retry, dead workers, lease ownership |
| `test_api.py` | Upload checks, API key and tickets, WebSocket origin, audio seeking, search, deletion |
| `test_models_runtime.py` | pyannote 4 output and arguments, streaming while Whisper decodes, CPU fallback |
| `test_intelligence.py` | LLM JSON handling, grounding, score arithmetic, masking, provider retries |
| `test_rag.py` | Hybrid ranking, index cache, citations, error statuses |
| `test_transcript_evidence.py` | Chunking and exact quote validation |
| `test_review_replay.py` | Saved-review decisions |
| `test_eval_tools.py` | The scripts in `eval/` |

They do not test model answer quality or live transcription accuracy. See `eval/` for measurements.
