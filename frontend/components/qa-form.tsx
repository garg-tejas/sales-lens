"use client";

import { useState } from "react";
import { askQuestion } from "../lib/api";
import type { QAResponse } from "../lib/types";

interface QAFormProps {
  callId: string;
  readOnly?: boolean;
  initialEvidence?: QAResponse;
  onInspect?: (start: number, end: number) => void;
}

export function QAForm({
  callId,
  readOnly = false,
  initialEvidence,
  onInspect,
}: QAFormProps) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState(initialEvidence?.answer || "");
  const [evidence, setEvidence] = useState<QAResponse | null>(
    initialEvidence || null,
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function onAsk(e: React.FormEvent) {
    e.preventDefault();
    if (readOnly || loading || !question.trim()) return;
    setLoading(true);
    setError("");
    setAnswer("");
    setEvidence(null);
    try {
      const out = await askQuestion(callId, question);
      setAnswer(out.answer);
      setEvidence(out);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Failed to get an answer. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <h4>Ask About This Call</h4>
      <form
        onSubmit={onAsk}
        className="qa-form-row"
        style={{ display: "flex", gap: 8 }}
      >
        <input
          className="input"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="When did the customer mention pricing?"
          aria-label="Question about the recorded transcript"
          maxLength={1000}
          disabled={loading || readOnly}
        />
        <button
          className="btn"
          disabled={readOnly || loading || !question.trim()}
          type="submit"
        >
          {loading ? (
            <span
              style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              <span
                className="animate-spin"
                style={{
                  display: "inline-block",
                  width: 14,
                  height: 14,
                  border: "2px solid rgba(255,255,255,0.3)",
                  borderTopColor: "white",
                  borderRadius: "50%",
                }}
              />
              Thinking...
            </span>
          ) : (
            "Ask"
          )}
        </button>
      </form>

      {error && (
        <div className="error-banner" style={{ marginTop: 12 }}>
          {error}
        </div>
      )}

      {answer && (
        <div
          className="animate-fade-in"
          style={{
            marginTop: 12,
            padding: "0.875rem 1rem",
            background: "var(--surface-hover)",
            borderRadius: "var(--radius-md)",
            fontSize: 14,
            lineHeight: 1.7,
            color: "var(--text-secondary)",
            borderLeft: "3px solid var(--accent)",
          }}
        >
          {answer}
          <p style={{ marginTop: 12, fontSize: 12 }}>
            {evidence?.grounding_status === "source_matched"
              ? "These passages match retrieved transcript text. Review whether they support the answer."
              : "No source passages were matched for this answer. Treat it as unverified."}
          </p>
          {!!evidence?.rejected_citations && (
            <p style={{ fontSize: 12 }}>
              {evidence.rejected_citations} unmatched citations were omitted.
            </p>
          )}
          {evidence?.citations?.map((citation) => (
            <blockquote
              key={citation.chunk_id + citation.quote}
              style={{
                margin: "12px 0 0",
                paddingLeft: 12,
                borderLeft: "2px solid var(--border)",
              }}
            >
              <p style={{ fontSize: 12 }}>
                {citation.start_time.toFixed(1)}–{citation.end_time.toFixed(1)}{" "}
                seconds{citation.speaker ? ` · ${citation.speaker}` : ""}
              </p>
              <p style={{ whiteSpace: "pre-wrap" }}>{citation.quote}</p>
              {onInspect ? (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() =>
                    onInspect(citation.start_time, citation.end_time)
                  }
                >
                  Inspect transcript interval
                </button>
              ) : null}
            </blockquote>
          ))}
        </div>
      )}
    </div>
  );
}
