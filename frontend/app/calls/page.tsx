"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { deleteCall, fetchCalls } from "../../lib/api";
import type { Call } from "../../lib/types";
import { EmptyState } from "../../components/empty-state";
import CallsLoading from "./loading";

function formatDate(dateStr: string): string {
  const date = new Date(dateStr);
  return date.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

const SEARCH_DELAY_MS = 250;

export default function CallsPage() {
  const [library, setLibrary] = useState<{ query: string; calls: Call[]; hasMore: boolean } | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [query, setQuery] = useState("");
  const [loadFailed, setLoadFailed] = useState(false);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let current = true;
    const timer = setTimeout(
      () =>
        fetchCalls(query.trim())
          .then((page) => {
            if (!current) return;
            setLibrary({ query: query.trim(), ...page });
            setLoadFailed(false);
          })
          .catch(() => {
            if (!current) return;
            setLibrary({ query: query.trim(), calls: [], hasMore: false });
            setLoadFailed(true);
          }),
      query ? SEARCH_DELAY_MS : 0,
    );
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [query, reload]);

  async function remove(call: Call) {
    if (!window.confirm(`Delete ${call.filename}? This erases its audio, transcript and insights.`)) return;
    setError("");
    try {
      await deleteCall(call.id);
      setLibrary((shown) => shown && { ...shown, calls: shown.calls.filter((row) => row.id !== call.id) });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The recording could not be deleted.");
    }
  }

  if (library === null) return <CallsLoading />;
  const { calls, hasMore } = library;

  async function showOlder() {
    setError("");
    setLoadingMore(true);
    try {
      const page = await fetchCalls(library!.query, calls.length);
      setLibrary((shown) => {
        if (shown?.query !== library!.query) return shown;
        // An upload in another tab shifts the pages, so a call can arrive twice.
        const known = new Set(shown.calls.map((call) => call.id));
        return { ...shown, calls: [...shown.calls, ...page.calls.filter((call) => !known.has(call.id))], hasMore: page.hasMore };
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Older calls could not be loaded.");
    } finally {
      setLoadingMore(false);
    }
  }

  const searching = query.trim() !== "";

  return (
    <main className="container">
      <div>
        <div style={{ marginBottom: 24 }}>
          <h1>Past Calls</h1>
          <p style={{ color: "var(--text-secondary)", fontSize: 14, marginTop: 4 }}>
            {loadFailed ? "Recording library unavailable" : searching ? `${calls.length}${hasMore ? "+" : ""} matching` : calls.length === 0 ? "No calls analyzed yet" : `${calls.length}${hasMore ? "+" : ""} call${calls.length > 1 ? "s" : ""}`}
          </p>
          <label>
            <span className="sr-only">Search filenames and transcripts</span>
            <input
              type="search"
              className="input"
              style={{ marginTop: 12 }}
              placeholder="Search everything that was said…"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          {error ? <p className="error-banner" role="alert" style={{ marginTop: 12 }}>{error}</p> : null}
        </div>

        {loadFailed ? (
          <div className="card load-failure" role="alert">
            <h2>Could not load recordings</h2>
            <p className="error-banner">The service could not return your recording library. This does not mean your recordings are missing.</p>
            <div className="load-failure-actions">
              <button type="button" className="btn" onClick={() => { setLibrary(null); setReload((value) => value + 1); }}>Try again</button>
            </div>
          </div>
        ) : calls.length === 0 ? (
          <div className="card">
            <EmptyState
              icon={
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
                  <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                  <line x1="12" y1="19" x2="12" y2="23" />
                  <line x1="8" y1="23" x2="16" y2="23" />
                </svg>
              }
              title={searching ? "No matching calls" : "No calls yet"}
              description={searching ? "No filename or transcript contains that text." : "Upload a recording to review its transcript and source-linked analysis."}
              action={searching ? undefined : { label: "Upload a Call", href: "/" }}
            />
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {calls.map((c) => (
              <div key={c.id} className="call-row">
              <Link
                className="call-link"
                href={`/calls/${c.id}`}
                style={{
                  display: "flex",
                  flex: 1,
                  minWidth: 0,
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "1rem 1.25rem",
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-md)",
                  transition: "all var(--transition)",
                  textDecoration: "none",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0, flex: 1 }}>
                  <div className="call-icon" style={{
                    width: 36,
                    height: 36,
                    borderRadius: "var(--radius-sm)",
                    background: "var(--accent-subtle)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    flexShrink: 0,
                  }}>
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
                      <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                    </svg>
                  </div>
                  <div style={{ minWidth: 0 }}>
                    <div className="call-name" style={{ fontWeight: 500, fontSize: 14, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {c.filename}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--text-tertiary)", marginTop: 2 }}>
                      {formatDate(c.created_at)}
                    </div>
                  </div>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 12, flexShrink: 0 }}>
                  {c.status !== "completed" ? <span className="badge badge-warning">{c.status}</span> : null}
                  <span className="badge badge-neutral">{c.language}</span>
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--text-tertiary)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="9 18 15 12 9 6" />
                  </svg>
                </div>
              </Link>
              <button type="button" className="btn btn-secondary" aria-label={`Delete ${c.filename}`} onClick={() => remove(c)}>
                Delete
              </button>
              </div>
            ))}
            {hasMore ? (
              <button type="button" className="btn btn-secondary" disabled={loadingMore} onClick={showOlder}>
                {loadingMore ? "Loading…" : "Show older calls"}
              </button>
            ) : null}
          </div>
        )}
      </div>
    </main>
  );
}
