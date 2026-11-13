# Offline transcript-evidence checks

From `backend/`:

```sh
python -m unittest discover -s tests -p test_transcript_evidence.py -q
```

These fixtures import only the standard-library `transcript_evidence` helper. No speech, embedding, FAISS, LLM, database, network or model execution occurs. They check time-span boundaries, overlapping segments, chunk sizing, exact quoted-source validation, invalid citations, duplicate handling and malformed-answer behavior. They do not test model answer quality, live transcription, or FAISS integration.
