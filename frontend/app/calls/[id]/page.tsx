"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { audioUrl, fetchInsights, fetchTicket, retryCall, streamCall } from "../../../lib/api";
import { useSetConnection } from "../../../components/connection-context";
import { RecordingReview } from "../../../components/recording-review";
import type {
  TranscriptSegment,
  Insights,
  ConnectionStatus as ConnectionStatusType,
} from "../../../lib/types";

const STABLE_STREAM_MS = 10_000;

function audioSource(callId: string, { ticket, expires_in }: { ticket: string; expires_in: number }) {
  return { url: audioUrl(callId, ticket), expiresAt: Date.now() + (expires_in - 1) * 1000 };
}

export default function CallDashboard() {
  const params = useParams<{ id: string }>();
  const [attempt, setAttempt] = useState(0);
  return (
    <CallReviewSession
      key={`${params.id}:${attempt}`}
      callId={params.id}
      onRestart={() => setAttempt((value) => value + 1)}
    />
  );
}

function CallReviewSession({ callId, onRestart }: { callId: string; onRestart: () => void }) {
  const [segments, setSegments] = useState<TranscriptSegment[]>([]);
  const [progress, setProgress] = useState(0);
  const [insights, setInsights] = useState<Insights | null>(null);
  const [connection, setConnection] =
    useState<ConnectionStatusType>("connecting");
  const [insightsLoading, setInsightsLoading] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [replayed, setReplayed] = useState(false);
  const [retryable, setRetryable] = useState(false);
  const [stage, setStage] = useState("");
  const [audio, setAudio] = useState<{ url: string; expiresAt: number }>();
  // Words arrive while Whisper decodes, before speakers are known.
  const [liveLines, setLiveLines] = useState<string[]>([]);
  const setGlobalConnection = useSetConnection();

  useEffect(() => {
    if (!callId) return;
    let lastSeq = 0;
    let terminal = false;
    let retries = 0;
    let openedAt = Infinity;
    let ws: WebSocket | null = null;
    let closedByUnmount = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;

    const fail = (message: string) => {
      terminal = true;
      setStreamError(message);
      setConnection("failed");
      setGlobalConnection("failed");
    };

    const connect = async (isRetry: boolean) => {
      setConnection(isRetry ? "reconnecting" : "connecting");
      openedAt = Infinity;
      let ticket: string;
      try {
        const credential = await fetchTicket(callId);
        ticket = credential.ticket;
        if (!closedByUnmount) setAudio((current) => current ?? audioSource(callId, credential));
      } catch (cause) {
        if (!closedByUnmount)
          fail(cause instanceof Error ? cause.message : "This recording could not be opened.");
        return;
      }
      if (closedByUnmount) return;
      ws = streamCall(
        callId,
        ticket,
        async (event) => {
          if (closedByUnmount) return;
          if (typeof event.seq === "number") {
            lastSeq = event.seq;
          }
          if (
            event.type === "transcript_snapshot" &&
            Array.isArray(event.segments)
          ) {
            setSegments(event.segments);
            setReplayed(event.replayed === true);
          }
          if (event.type === "error") {
            setRetryable(event.retryable === true);
            fail(event.message || "The recording review could not be loaded.");
            return;
          }
          if (event.type === "status") {
            setProgress(event.progress || 0);
            setStage(event.stage || "");
          }
          if (event.type === "transcript_word" && typeof event.segment_index === "number") {
            const index = event.segment_index;
            setProgress(event.progress || 0);
            setLiveLines((lines) => {
              const next = [...lines];
              next[index] = (next[index] ?? "") + (event.word ?? "");
              return next;
            });
          }
          if (event.type === "transcript_segment" && event.segment) {
            setProgress(event.progress || 0);
            if (!event.is_partial) {
              setSegments((s) => {
                const last = s[s.length - 1];
                if (
                  last &&
                  last.start_time === event.segment!.start_time &&
                  last.end_time === event.segment!.end_time &&
                  last.text === event.segment!.text
                ) {
                  return s;
                }
                return [...s, event.segment!];
              });
            }
          }
          if (event.type === "completed") {
            terminal = true;
            setProgress(100);
            setConnection("completed");
            setGlobalConnection("completed");
            setInsightsLoading(true);
            try {
              const data = await fetchInsights(callId);
              if (!closedByUnmount) {
                setInsights(data);
                if (!data)
                  setStreamError(
                    "The transcript is ready, but recorded insights are unavailable.",
                  );
              }
            } catch {
              if (!closedByUnmount)
                setStreamError(
                  "The transcript is ready, but its insights could not be loaded.",
                );
            } finally {
              if (!closedByUnmount) setInsightsLoading(false);
            }
          }
        },
        lastSeq,
      );

      ws.onopen = () => {
        openedAt = Date.now();
        setConnection("connected");
        setGlobalConnection("connected");
      };
      ws.onclose = () => {
        if (closedByUnmount || terminal) return;
        // Only streams that keep dropping at once use up the retries.
        retries = Date.now() - openedAt > STABLE_STREAM_MS ? 1 : retries + 1;
        if (retries > 5) {
          fail("The stream closed repeatedly. Reopen this recording to try review again.");
          return;
        }
        setConnection("reconnecting");
        setGlobalConnection("reconnecting");
        retryTimer = setTimeout(() => connect(true), 1200);
      };
    };

    connect(false);
    setGlobalConnection("connecting");
    return () => {
      closedByUnmount = true;
      if (retryTimer) clearTimeout(retryTimer);
      ws?.close();
      setGlobalConnection(null);
    };
  }, [callId, setGlobalConnection]);

  async function renewAudio() {
    // Any other error, such as a missing recording, would fail again.
    if (!audio || Date.now() < audio.expiresAt) return;
    try {
      setAudio(audioSource(callId, await fetchTicket(callId)));
    } catch (cause) {
      setStreamError(cause instanceof Error ? cause.message : "The recording could not be opened.");
    }
  }

  async function retry() {
    try {
      await retryCall(callId);
      onRestart();
    } catch (cause) {
      setStreamError(cause instanceof Error ? cause.message : "The recording could not be queued again.");
    }
  }

  return (
    <RecordingReview
      callId={callId}
      segments={segments}
      progress={progress}
      connection={connection}
      insights={insights}
      insightsLoading={insightsLoading}
      streamError={streamError}
      replayed={replayed}
      stage={stage}
      liveLines={liveLines}
      audioSrc={audio?.url}
      onAudioError={renewAudio}
      onRetry={retryable ? retry : undefined}
    />
  );
}
