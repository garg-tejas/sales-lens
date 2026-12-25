import type { ActionItem, ConversationMetrics, Insights, Objection } from "../lib/types";

interface InsightsPanelProps {
  insights: Insights | null;
  isLoading: boolean;
  onInspect?: (timestamp: number) => void;
}

const LEVEL_BADGES: Record<string, string> = {
  high: "badge-danger",
  medium: "badge-warning",
  low: "badge-neutral",
};

function clock(seconds: number): string {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

function EvidenceItem({
  item,
  level,
  tone,
  onInspect,
}: {
  item: Objection | ActionItem;
  level?: string;
  tone: "danger" | "accent";
  onInspect?: (timestamp: number) => void;
}) {
  const timestamp = item.timestamp;
  return (
    <div
      style={{
        padding: "0.625rem 0.75rem",
        background: `var(--${tone}-subtle)`,
        borderRadius: "var(--radius-sm)",
        fontSize: 14,
        borderLeft: `3px solid var(--${tone})`,
      }}
    >
      {item.text}
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6, marginTop: 6 }}>
        {level ? <span className={`badge ${LEVEL_BADGES[level] ?? "badge-neutral"}`}>{level}</span> : null}
        {item.speaker ? <span className="badge badge-neutral">{item.speaker}</span> : null}
        {typeof timestamp === "number" ? (
          <button
            type="button"
            className="transcript-time"
            aria-label={`Go to ${clock(timestamp)} in the transcript`}
            onClick={() => onInspect?.(timestamp)}
          >
            {clock(timestamp)}
          </button>
        ) : null}
        {item.grounded === false ? (
          <span className="badge badge-warning">not found in transcript</span>
        ) : null}
      </div>
    </div>
  );
}

function ConversationStats({ metrics }: { metrics: ConversationMetrics }) {
  const speakers = Object.entries(metrics.speakers ?? {});
  const heatmap = metrics.objection_heatmap ?? [];
  const peak = Math.max(1, ...heatmap);
  if (!speakers.length) return null;
  return (
    <div>
      <h4>Conversation</h4>
      {speakers.map(([name, stats]) => (
        <div key={name} style={{ marginBottom: 10, fontSize: 13 }}>
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <strong>{name}</strong>
            <span>{Math.round(stats.talk_share * 100)}% of talk time</span>
          </div>
          <div className="progress-bar">
            <div className="progress-bar-fill" style={{ width: `${stats.talk_share * 100}%` }} />
          </div>
          <span style={{ color: "var(--text-tertiary)" }}>
            {stats.questions} questions · {stats.words_per_minute} words/min · longest monologue{" "}
            {clock(stats.longest_monologue_sec)}
          </span>
        </div>
      ))}
      {heatmap.some(Boolean) ? (
        <div>
          <p style={{ fontSize: 13, marginBottom: 4 }}>Where objections cluster</p>
          <div
            role="img"
            aria-label={`Objections per tenth of the call: ${heatmap.join(", ")}`}
            style={{ display: "flex", gap: 2 }}
          >
            {heatmap.map((count, index) => (
              <span
                key={index}
                style={{
                  flex: 1,
                  height: 14,
                  background: count ? "var(--danger)" : "var(--border)",
                  opacity: count ? 0.4 + (0.6 * count) / peak : 1,
                }}
              />
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

export function InsightsPanel({ insights, isLoading, onInspect }: InsightsPanelProps) {
  if (isLoading) {
    return (
      <div>
        <h4>Insights</h4>
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="skeleton" style={{ height: 64, width: "100%" }} />
          <div className="skeleton" style={{ height: 48, width: "80%" }} />
          <div className="skeleton" style={{ height: 48, width: "90%" }} />
        </div>
      </div>
    );
  }

  if (!insights) {
    return (
      <div>
        <h4>Insights</h4>
        <p style={{ color: "var(--text-tertiary)", fontSize: 14, textAlign: "center", padding: "2rem 0" }}>
          No recorded analysis is available for this view.
        </p>
      </div>
    );
  }

  const score = insights.call_score?.total;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <h4>Insights</h4>

      {score !== undefined && score !== null && (
        <div style={{
          display: "flex",
          alignItems: "center",
          gap: 16,
          padding: 16,
          background: "var(--surface-hover)",
          borderRadius: "var(--radius-md)",
        }}>
          <div style={{
            width: 56,
            height: 56,
            borderRadius: "50%",
            border: `3px solid ${score >= 70 ? "var(--success)" : score >= 40 ? "var(--warning)" : "var(--danger)"}`,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            fontSize: 20,
            fontWeight: 700,
            color: score >= 70 ? "var(--success)" : score >= 40 ? "var(--warning)" : "var(--danger)",
            flexShrink: 0,
          }}>
            {score}
          </div>
          <div>
            <div style={{ fontWeight: 600, fontSize: 14 }}>Recorded call score</div>
            <div style={{ fontSize: 13, color: "var(--text-tertiary)" }}>
              {insights.analysis_source === "rules"
                ? "Keyword rules: the language model was unavailable."
                : "Generated guidance. Review it against the transcript."}
            </div>
          </div>
        </div>
      )}

      {insights.diarization && insights.diarization !== "pyannote" ? (
        <p className="error-banner">
          {insights.diarization === "roles_unknown"
            ? "The agent and the customer could not be identified, so speakers are numbered."
            : "Speakers could not be separated, so talk time and roles are incomplete."}
        </p>
      ) : null}

      {insights.call_score?.breakdown ? (
        <dl style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: "4px 12px", margin: 0, fontSize: 13 }}>
          {Object.entries(insights.call_score.breakdown).map(([name, value]) => (
            <div key={name} style={{ display: "contents" }}>
              <dt style={{ textTransform: "capitalize" }}>{name.replaceAll("_", " ")}</dt>
              <dd style={{ margin: 0, fontWeight: 600, textAlign: "right" }}>{value}</dd>
            </div>
          ))}
        </dl>
      ) : null}

      {insights.metrics ? <ConversationStats metrics={insights.metrics} /> : null}

      {insights.summary && (
        <div>
          <h4>Summary</h4>
          <p style={{ fontSize: 14, color: "var(--text-secondary)", lineHeight: 1.7 }}>
            {insights.summary}
          </p>
        </div>
      )}

      {insights.key_topics && insights.key_topics.length > 0 && (
        <div>
          <h4>Key Topics</h4>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {insights.key_topics.map((topic, i) => (
              <span key={i} className="badge badge-accent">{topic}</span>
            ))}
          </div>
        </div>
      )}

      {insights.objections && insights.objections.length > 0 && (
        <div>
          <h4>Objections</h4>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {insights.objections.map((item, i) => (
              <EvidenceItem key={i} item={item} level={item.severity} tone="danger" onInspect={onInspect} />
            ))}
          </div>
        </div>
      )}

      {insights.action_items && insights.action_items.length > 0 && (
        <div>
          <h4>Action Items</h4>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {insights.action_items.map((item, i) => (
              <EvidenceItem key={i} item={item} level={item.priority} tone="accent" onInspect={onInspect} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
