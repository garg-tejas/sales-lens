"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ConnectionStatus } from "./connection-status";
import { InsightsPanel } from "./insights-panel";
import { SentimentChartComponent } from "./sentiment-chart";
import { QAForm } from "./qa-form";
import { elapsed } from "../lib/time";
import type {
  ConnectionStatus as ReviewStatus,
  Insights,
  QAResponse,
  TranscriptSegment,
} from "../lib/types";

interface RecordingReviewProps {
  callId: string;
  segments: TranscriptSegment[];
  progress: number;
  connection: ReviewStatus;
  insights: Insights | null;
  insightsLoading: boolean;
  streamError?: string | null;
  insightsFailed?: boolean;
  onReload?: () => void;
  replayed?: boolean;
  readOnly?: boolean;
  initialEvidence?: QAResponse;
  stage?: string;
  liveLines?: string[];
  audioSrc?: string;
  onAudioError?: () => void;
  onRetry?: () => void;
}

const STAGE_LABELS: Record<string, string> = {
  queued: "Waiting for a free worker",
  transcribing: "Transcribing",
  diarizing: "Separating speakers",
  analyzing: "Analyzing the conversation",
};

export function RecordingReview({
  callId,
  segments,
  progress,
  connection,
  insights,
  insightsLoading,
  streamError,
  insightsFailed,
  onReload,
  replayed,
  readOnly,
  initialEvidence,
  stage,
  liveLines = [],
  audioSrc,
  onAudioError,
  onRetry,
}: RecordingReviewProps) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [notice, setNotice] = useState("");
  const [playing, setPlaying] = useState<number | null>(null);
  // An object, so choosing the same segment twice seeks twice.
  const [seek, setSeek] = useState<{ seconds: number } | null>(null);
  const player = useRef<HTMLAudioElement>(null);
  // Where to continue when a failed source is replaced.
  const interrupted = useRef<{ seconds: number; playing: boolean } | null>(null);
  const rows = useRef(new Map<number, HTMLLIElement>());
  const speakers = [...new Set(segments.map((segment) => segment.speaker))];
  const end = Math.max(
    0,
    ...segments.map((segment) =>
      Number.isFinite(segment.end_time) ? segment.end_time : 0,
    ),
  );
  const matches = segments
    .map((segment, index) => ({ segment, index }))
    .filter(({ segment }) =>
      `${segment.speaker} ${segment.text}`
        .toLowerCase()
        .includes(query.toLowerCase()),
    );
  const processing =
    !streamError &&
    connection !== "completed" &&
    connection !== "failed" &&
    progress < 100;

  useEffect(() => {
    if (selected === null) return;
    const row = rows.current.get(selected);
    row?.scrollIntoView({
      block: "nearest",
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
        ? "auto"
        : "smooth",
    });
    row?.focus({ preventScroll: true });
  }, [selected, query]);

  useEffect(() => {
    if (seek && player.current) player.current.currentTime = seek.seconds;
  }, [seek]);

  function select(index: number) {
    setQuery("");
    setSelected(index);
    setSeek({ seconds: segments[index].start_time });
    setNotice(`Selected transcript segment ${index + 1}.`);
  }

  function inspect(start: number, finish: number) {
    const index = segments.findIndex((segment) =>
      start === finish
        ? segment.start_time <= start && segment.end_time >= start
        : segment.start_time < finish && segment.end_time > start,
    );
    if (index < 0) {
      setNotice("That source interval is outside the available transcript.");
      return;
    }
    select(index);
  }

  function followPlayback(seconds: number) {
    const index = segments.findIndex(
      (segment) => segment.start_time <= seconds && segment.end_time > seconds,
    );
    setPlaying(index < 0 ? null : index);
  }

  // With nothing loaded, empty panels would read as an empty recording.
  if (connection === "failed" && !segments.length && !insights) {
    return (
      <main className="container">
        <div className="card load-failure" role="alert">
          <h1>This recording could not be shown</h1>
          <p className="error-banner">{streamError ?? "The recording review could not be loaded."}</p>
          <div className="load-failure-actions">
            {onRetry ? (
              <button type="button" className="btn" onClick={onRetry}>Retry processing</button>
            ) : null}
            {onReload ? (
              <button type="button" className={onRetry ? "btn btn-secondary" : "btn"} onClick={onReload}>Try again</button>
            ) : null}
            <Link href="/calls" className="btn btn-secondary">Back to the library</Link>
          </div>
        </div>
      </main>
    );
  }

  return (
    <main className="container">
      <header className="review-header">
        <div>
          <p className="eyebrow">Recording / source review</p>
          <h1>Read the conversation in context.</h1>
          <p className="muted">
            Words appear while the recording is transcribed. Speakers follow once
            they have been separated.
          </p>
          <div className="review-meta">
            <span className="eyebrow">
              Available segments<strong>{segments.length}</strong>
            </span>
            <span className="eyebrow">
              Transcript extent<strong>{segments.length ? elapsed(end) : "Not recorded"}</strong>
            </span>
            <span className="eyebrow">
              Review mode
              <strong>
                {replayed ? "Saved transcript replay" : "Recording session"}
              </strong>
            </span>
          </div>
        </div>
        <ConnectionStatus status={connection} />
      </header>
      {streamError ? (
        <p className="error-banner" role="alert">
          {streamError}{" "}
          {onRetry ? (
            <button type="button" className="btn btn-secondary" onClick={onRetry}>
              Retry processing
            </button>
          ) : null}
        </p>
      ) : null}
      {processing ? (
        <section className="review-progress" aria-label="Recording processing">
          <p className="eyebrow">
            <span>{STAGE_LABELS[stage ?? ""] ?? "Processing recording"}</span>
            <span>{Math.round(progress)}%</span>
          </p>
          <progress
            max={100}
            value={progress}
            aria-label="Recording processing progress"
            style={{ width: "100%" }}
          />
          {!segments.length && liveLines.length ? (
            <p className="transcript-text" data-testid="live-transcript">
              {liveLines.slice(-3).join(" ")}
            </p>
          ) : null}
        </section>
      ) : null}
      <section
        className="timeline-panel"
        aria-label="Transcript interval navigation"
      >
        <div className="timeline-header">
          <p className="eyebrow">A map of the available transcript</p>
          <p>
            {audioSrc
              ? "Select a segment to move the recording there"
              : "Inspect a segment · audio playback is unavailable"}
          </p>
        </div>
        {audioSrc ? (
          <audio
            ref={player}
            controls
            preload="metadata"
            src={audioSrc}
            aria-label="Call recording"
            style={{ width: "100%", marginBottom: 12 }}
            onTimeUpdate={(event) => followPlayback(event.currentTarget.currentTime)}
            onError={(event) => {
              const { currentTime, paused } = event.currentTarget;
              interrupted.current = { seconds: currentTime, playing: !paused };
              onAudioError?.();
            }}
            onLoadedMetadata={(event) => {
              if (!interrupted.current) return;
              const { seconds, playing } = interrupted.current;
              interrupted.current = null;
              event.currentTarget.currentTime = seconds;
              if (playing) void event.currentTarget.play().catch(() => {});
            }}
          />
        ) : null}
        {!segments.length ? (
          <p className="timeline-empty">
            No transcript intervals are available yet.
          </p>
        ) : (
          speakers.map((speaker) => (
            <div className="timeline-track-row" key={speaker}>
              <span title={speaker}>{speaker || "Speaker unrecorded"}</span>
              <div className="timeline-track">
                {segments.map((segment, index) =>
                  segment.speaker === speaker && end > 0 ? (
                    <button
                      type="button"
                      className="timeline-segment"
                      key={index}
                      data-selected={selected === index}
                      style={{
                        left: `${Math.max(0, (segment.start_time / end) * 100)}%`,
                        width: `${Math.max(0.7, ((segment.end_time - segment.start_time) / end) * 100)}%`,
                      }}
                      aria-label={`Inspect ${speaker} at ${elapsed(segment.start_time)}`}
                      onClick={() => select(index)}
                    />
                  ) : null,
                )}
              </div>
            </div>
          ))
        )}
        {end > 0 ? (
          <div className="timeline-axis">
            <span>0:00</span>
            <span>{elapsed(end / 2)}</span>
            <span>{elapsed(end)}</span>
          </div>
        ) : null}
      </section>
      <div className="review-grid">
        <section className="card" aria-label="Recorded transcript">
          <div className="section-heading">
            <h2>The conversation</h2>
            <span className="eyebrow">
              {matches.length} / {segments.length} segments
            </span>
          </div>
          <div className="transcript-tools">
            <label>
              <span className="sr-only">Search the transcript</span>
              <input
                type="search"
                className="input"
                placeholder="Find a phrase or speaker…"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            {query ? (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setQuery("")}
              >
                Clear
              </button>
            ) : null}
          </div>
          <p className="sr-only" role="status">
            {notice}
          </p>
          {!matches.length ? (
            <p className="empty-transcript">
              {query
                ? "No matching transcript segments."
                : processing
                  ? "Waiting for processed transcript segments…"
                  : "No transcript text was recorded."}
            </p>
          ) : null}
          <ol
            className="transcript-list"
            style={{ listStyle: "none", margin: 0, padding: 0 }}
          >
            {matches.map(({ segment, index }) => (
              <li
                key={index}
                tabIndex={-1}
                ref={(element) => {
                  if (element) rows.current.set(index, element);
                  else rows.current.delete(index);
                }}
                className="transcript-row"
                data-selected={selected === index || playing === index}
              >
                <button
                  type="button"
                  className="transcript-time"
                  aria-label={`Select transcript segment ${index + 1} at ${elapsed(segment.start_time)}`}
                  onClick={() => select(index)}
                >
                  {elapsed(segment.start_time)}
                </button>
                <div>
                  <span className="transcript-speaker">
                    {segment.speaker || "Speaker unrecorded"} /{" "}
                    {elapsed(segment.start_time)}–{elapsed(segment.end_time)}
                  </span>
                  <p className="transcript-text">{segment.text}</p>
                </div>
              </li>
            ))}
          </ol>
          <p className="transcript-notice">
            Intervals come from transcript segments. They are not exact word
            alignment, and speaker labels may need review.
          </p>
        </section>
        <aside className="review-side" aria-label="Recorded analysis">
          <section className="card">
            <InsightsPanel
              insights={insights}
              isLoading={insightsLoading}
              failed={insightsFailed}
              onInspect={(timestamp) => inspect(timestamp, timestamp)}
            />
          </section>
          <section className="card">
            <SentimentChartComponent
              data={insights?.sentiment_timeline || []}
              failed={insightsFailed}
            />
          </section>
        </aside>
      </div>
      <section
        className="card"
        style={{ marginTop: 20 }}
        aria-label="Source-linked questions"
      >
        <QAForm
          key={callId}
          callId={callId}
          readOnly={readOnly}
          initialEvidence={initialEvidence}
          onInspect={inspect}
        />
      </section>
    </main>
  );
}
