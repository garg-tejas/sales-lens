"use client";

import { useState } from "react";
import { RecordingReview } from "../recording-review";
import type { Insights, QAResponse, TranscriptSegment } from "../../lib/types";

const segments: TranscriptSegment[] =
  process.env.NODE_ENV === "development"
    ? [
        {
          speaker: "Agent",
          text: "Which part of the current process takes the most time?",
          start_time: 0,
          end_time: 8,
        },
        {
          speaker: "Customer",
          text: "We spend too long compiling the weekly report. Please send the pricing and a sample export.",
          start_time: 10,
          end_time: 25,
        },
        {
          speaker: "Agent",
          text: "I will send the pricing and a sample export for review. We can decide on next steps after that.",
          start_time: 26,
          end_time: 42,
        },
      ]
    : [];
const insights: Insights =
  process.env.NODE_ENV === "development"
    ? {
        summary:
          "Synthetic example: a reporting workflow, a pricing question, and an agreed follow-up.",
        key_topics: ["reporting", "pricing"],
        analysis_source: "synthetic fixture",
        diarization: "pyannote",
        call_score: {
          total: 74,
          breakdown: { rapport: 78, needs_discovery: 82, objection_handling: 60, next_steps: 76 },
        },
        metrics: {
          speakers: {
            Agent: { talk_share: 0.62, words_per_minute: 68, questions: 1, longest_monologue_sec: 16 },
            Customer: { talk_share: 0.38, words_per_minute: 64, questions: 0, longest_monologue_sec: 15 },
          },
          speaker_turns: 3,
          objection_heatmap: [0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
        },
        objections: [
          {
            text: "The weekly report takes too long to compile.",
            severity: "medium",
            speaker: "Customer",
            timestamp: 10,
            grounded: true,
          },
        ],
        action_items: [
          {
            text: "Send pricing and a sample export.",
            priority: "high",
            speaker: "Agent",
            timestamp: 26,
            grounded: true,
          },
        ],
        sentiment_timeline: [
          { timestamp: 0, score: 0.1 },
          { timestamp: 10, score: -0.1 },
          { timestamp: 26, score: 0.15 },
        ],
      }
    : {};
const evidence: QAResponse =
  process.env.NODE_ENV === "development"
    ? {
        answer:
          "In this synthetic example, the customer asks for pricing and a sample export.",
        grounding_status: "source_matched",
        citations: [
          {
            chunk_id: "synthetic-source-1",
            speaker: "Customer",
            quote: "Please send the pricing and a sample export.",
            start_time: 10,
            end_time: 25,
          },
        ],
      }
    : { answer: "" };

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
