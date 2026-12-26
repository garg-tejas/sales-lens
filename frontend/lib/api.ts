const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const KEY_STORAGE = "saleslens.api-key";

/** Fired when the API answers 401, so the access form can open. */
export const LOCKED_EVENT = "saleslens:locked";

import type { Call, Insights, QAResponse, StreamEvent } from "./types";

const UNREACHABLE = "Could not reach the SalesLens server. Check your connection and try again in a minute.";

export function saveApiKey(key: string): void {
  // Session storage: the key is gone once the tab is closed.
  sessionStorage.setItem(KEY_STORAGE, key);
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const key = sessionStorage.getItem(KEY_STORAGE);
  if (key) headers.set("Authorization", `Bearer ${key}`);
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, { cache: "no-store", ...init, headers });
  } catch {
    // The browser only says "Failed to fetch", which tells the reader nothing.
    throw new Error(UNREACHABLE);
  }
  if (res.status === 401) window.dispatchEvent(new Event(LOCKED_EVENT));
  return res;
}

async function failure(res: Response, fallback: string): Promise<Error> {
  const body: unknown = await res.json().catch(() => null);
  const detail = body && typeof body === "object" && "detail" in body ? body.detail : null;
  return new Error(typeof detail === "string" ? detail : fallback);
}

export async function uploadCall(file: File): Promise<{ call_id: string }> {
  const body = new FormData();
  body.append("file", file);
  const res = await request("/calls/upload", { method: "POST", body });
  if (!res.ok) throw await failure(res, "Failed to upload call. Please try again.");
  return res.json();
}

const CALLS_PER_PAGE = 50;

/** One page of the library, and whether older calls follow it. */
export async function fetchCalls(query: string, offset = 0): Promise<{ calls: Call[]; hasMore: boolean }> {
  const params = new URLSearchParams({ q: query, limit: String(CALLS_PER_PAGE + 1), offset: String(offset) });
  const res = await request(`/calls?${params}`);
  if (!res.ok) throw new Error("The recording library could not be loaded.");
  const rows: Call[] = await res.json();
  return { calls: rows.slice(0, CALLS_PER_PAGE), hasMore: rows.length > CALLS_PER_PAGE };
}

export async function deleteCall(callId: string): Promise<void> {
  const res = await request(`/calls/${callId}`, { method: "DELETE" });
  if (!res.ok) throw await failure(res, "The recording could not be deleted.");
}

export async function retryCall(callId: string): Promise<void> {
  const res = await request(`/calls/${callId}/retry`, { method: "POST" });
  if (!res.ok) throw await failure(res, "The recording could not be queued again.");
}

export async function fetchInsights(callId: string): Promise<Insights | null> {
  const res = await request(`/calls/${callId}/insights`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error("The recorded insights could not be loaded.");
  return res.json();
}

export async function askQuestion(callId: string, question: string): Promise<QAResponse> {
  const res = await request(`/calls/${callId}/query`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  if (!res.ok) throw await failure(res, "Failed to get an answer. Please try again.");
  return res.json();
}

/** A short-lived credential: browsers cannot send headers with WebSockets or audio. */
export async function fetchTicket(callId: string): Promise<{ ticket: string; expires_in: number }> {
  const res = await request(`/calls/${callId}/ticket`, { method: "POST" });
  if (!res.ok) throw await failure(res, "This recording could not be opened.");
  return res.json();
}

export function audioUrl(callId: string, ticket: string): string {
  return `${API}/calls/${callId}/audio?ticket=${encodeURIComponent(ticket)}`;
}

export function streamCall(
  callId: string,
  ticket: string,
  onEvent: (event: StreamEvent) => void,
  sinceSeq = 0,
): WebSocket {
  const wsBase = API.replace(/^http/, "ws");
  const ws = new WebSocket(
    `${wsBase}/calls/${callId}/stream?since_seq=${sinceSeq}&ticket=${encodeURIComponent(ticket)}`,
  );
  ws.onmessage = (e) => {
    try {
      const event: unknown = JSON.parse(e.data);
      if (!event || typeof event !== "object" || !("type" in event) || typeof event.type !== "string") throw new Error("Invalid event");
      onEvent(event as StreamEvent);
    } catch {
      onEvent({ type: "error", message: "An invalid stream event was received. No further processing was requested." });
      ws.close();
    }
  };
  return ws;
}
