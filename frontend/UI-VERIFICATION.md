# Recording review verification

Checked locally on 26 October 2026. No model, speech or embedding service ran.

- The development-only `/design-preview` composes the real recording-review presentation with clearly labeled synthetic transcript and citation fixtures. It does not mount the processing/WebSocket controller.
- Search narrows the transcript; inspecting a cited interval clears the filter, focuses and selects the containing segment.
- Empty transcript and missing analysis are stated explicitly. Failed review and completed review have distinct statuses; fixture question controls are disabled.
- At 390px, the checked review has no document overflow or browser error logs.
- Lint has zero errors and one existing custom-font warning. TypeScript and the production build pass.
- Production `/design-preview` returns HTTP 404. Synthetic fixture identifiers/text are absent from production static JavaScript.
- Eighteen offline backend tests pass, including isolated execution of the actual WebSocket handler with model/database/file operations forbidden during cached replay. These are not full Redis/provider integration tests.

Completed cache replay restores an authoritative transcript snapshot. Processing or failed attempts do not automatically start another model run on reconnect. This is not a durable job system or an atomic multi-worker lease; interrupted work and cache expiry still need explicit recovery design.

Screenshot: `E:/Codes/portfolio-ui-previews/saleslens-mobile.png` (synthetic UI fixture).

## December 2026 update

Checked on 24 December 2026 in Chromium against a running stack: PostgreSQL 16, Redis, the API with `API_KEY` set, faster-whisper `tiny.en` and MiniLM on CPU, and the public JFK sample as an MP3. No Hugging Face token was used, so diarization and the LLM were unavailable.

- The access form opens on the first 401 and unlocks the library.
- Words appear while Whisper decodes, then the final transcript replaces them.
- Selecting a segment seeks the recording to its start.
- Missing diarization, the keyword-rule fallback and an unavailable LLM are each stated in the page.
- A failed job offers Retry, and retrying completed the call.
- Reloading replays the saved transcript. Search finds a spoken word. Delete removes the audio file and index.
- `/design-preview` has no horizontal overflow at 390px.
