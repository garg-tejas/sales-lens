import type { ConnectionStatus as ConnectionStatusType } from "../lib/types";

interface ConnectionStatusProps {
  status: ConnectionStatusType;
}

const statusConfig: Record<ConnectionStatusType, { label: string; color: string; bgColor: string }> = {
  connected: { label: "Stream connected", color: "#15803d", bgColor: "#22c55e" },
  connecting: { label: "Connecting", color: "#b45309", bgColor: "#f59e0b" },
  reconnecting: { label: "Reconnecting", color: "#b45309", bgColor: "#f59e0b" },
  closed: { label: "Stream closed", color: "#4e606b", bgColor: "#667681" },
  completed: { label: "Review ready", color: "#345b46", bgColor: "#4b725f" },
  failed: { label: "Review needs attention", color: "#a24d43", bgColor: "#a24d43" },
};

export function ConnectionStatus({ status }: ConnectionStatusProps) {
  const config = statusConfig[status];

  return (
    <span className="badge" style={{
      background: config.bgColor + "15",
      color: config.color,
      gap: 6,
    }}>
      <span style={{
        display: "inline-block",
        width: 6,
        height: 6,
        borderRadius: "50%",
        background: config.bgColor,
        animation: status === "connecting" || status === "reconnecting" ? "pulse 1.5s ease-in-out infinite" : "none",
      }} />
      {config.label}
    </span>
  );
}
