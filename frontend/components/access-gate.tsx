"use client";

import { useEffect, useRef } from "react";
import { LOCKED_EVENT, saveApiKey } from "../lib/api";

/** Asks for the API key when the backend requires one. */
export function AccessGate() {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const open = () => {
      if (!dialog.current?.open) dialog.current?.showModal();
    };
    window.addEventListener(LOCKED_EVENT, open);
    return () => window.removeEventListener(LOCKED_EVENT, open);
  }, []);

  return (
    <dialog ref={dialog} className="card" aria-labelledby="access-title" style={{ margin: "auto", maxWidth: 420 }}>
      <h2 id="access-title">This workspace is private</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          saveApiKey(String(new FormData(event.currentTarget).get("key") ?? "").trim());
          window.location.reload();
        }}
      >
        <label>
          API key
          <input className="input" name="key" type="password" autoComplete="off" required />
        </label>
        <button className="btn" type="submit" style={{ marginTop: 12 }}>
          Continue
        </button>
      </form>
    </dialog>
  );
}
