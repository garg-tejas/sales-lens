"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { streamCall, fetchInsights } from "../../../lib/api";
import { useSetConnection } from "../../../components/connection-context";
import { RecordingReview } from "../../../components/recording-review";
import type {
  TranscriptSegment,
  Insights,
  ConnectionStatus as ConnectionStatusType,
} from "../../../lib/types";

export default function CallDashboard() {
  const params = useParams<{ id: string }>();
  return <CallReviewSession key={params.id} callId={params.id} />;
}

function CallReviewSession({ callId }: { callId: string }) {
  const [segments, setSegments] = useState<TranscriptSegment[]>([]);
  const [progress, setProgress] = useState(0);
  const [insights, setInsights] = useState<Insights | null>(null);
  const [connection, setConnection] =
    useState<ConnectionStatusType>("connecting");
  const [insightsLoading, setInsightsLoading] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [replayed, setReplayed] = useState(false);
  const setGlobalConnection = useSetConnection();

  useEffect(() => {
    if (!callId) return;
    let lastSeq = 0;
    let terminal = false;
    let retries = 0;
    let ws: WebSocket | null = null;
    let closedByUnmount = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = (isRetry: boolean) => {
      setConnection(isRetry ? "reconnecting" : "connecting");
      ws = streamCall(
        callId,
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
            terminal = true;
            setStreamError(
              event.message || "The recording review could not be loaded.",
            );
            setConnection("failed");
            setGlobalConnection("failed");
            return;
          }
          if (event.type === "status") {
            setProgress(event.progress || 0);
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
        setConnection("connected");
        setGlobalConnection("connected");
      };
      ws.onclose = () => {
        if (closedByUnmount || terminal) return;
        retries += 1;
        if (retries > 5) {
          terminal = true;
          setStreamError(
            "The stream closed repeatedly. Reopen this recording to try review again.",
          );
          setConnection("failed");
          setGlobalConnection("failed");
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
    />
  );
}
