"use client";

import { useState } from "react";
import { RecordingReview } from "../recording-review";
import { sampleAnswer as evidence, sampleInsights as insights, sampleSegments as segments } from "../../lib/sample";

export function ReviewPreview() {
  const [mode, setMode] = useState("completed");
  if (process.env.NODE_ENV !== "development") return null;
  return (
    <>
      <aside
        role="note"
        style={{
          background: "#ead8a2",
          color: "#342f20",
          padding: "15px 25px",
          fontSize: 12,
        }}
      >
        <strong>ISOLATED UI FIXTURES</strong>
        <p>
          Synthetic transcript and analysis, not project results. Processing and
          question API actions are disabled.
        </p>
        <label>
          Preview state{" "}
          <select
            value={mode}
            onChange={(event) => setMode(event.target.value)}
          >
            <option value="completed">Saved review</option>
            <option value="loading">Processing</option>
            <option value="empty">Empty transcript</option>
            <option value="error">Recorded attempt unavailable</option>
          </select>
        </label>
      </aside>
      <RecordingReview
        key={mode}
        callId="synthetic-review"
        segments={
          mode === "empty"
            ? []
            : mode === "loading"
              ? segments.slice(0, 1)
              : segments
        }
        stage={mode === "loading" ? "transcribing" : undefined}
        progress={mode === "loading" ? 30 : 100}
        connection={
          mode === "loading"
            ? "connected"
            : mode === "error"
              ? "failed"
              : "completed"
        }
        insights={mode === "loading" || mode === "empty" ? null : insights}
        insightsLoading={mode === "loading"}
        streamError={
          mode === "error"
            ? "Illustrative error: a previous processing attempt was recorded. No duplicate analysis was started."
            : null
        }
        replayed={mode === "completed"}
        readOnly
        initialEvidence={mode === "completed" ? evidence : undefined}
      />
    </>
  );
}
