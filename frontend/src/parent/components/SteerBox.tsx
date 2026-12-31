// Send a steering note or request a fresh batch with no change to the note.
import { useState } from "react";
import type { FormEvent, JSX } from "react";

import type { ApiClient } from "../../shared/api";

interface SteerBoxProps {
  api: ApiClient;
  sessionId: string;
  latestIdea?: string;
}

export function SteerBox({ api, sessionId, latestIdea }: SteerBoxProps): JSX.Element {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState("");
  const [requestedAt, setRequestedAt] = useState<string | null>(null);
  const waiting = requestedAt !== null && requestedAt === (latestIdea ?? "");
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState("");

  async function send(action: "steer" | "suggest-now"): Promise<void> {
    setBusy(true);
    setFeedback("");
    setError("");
    try {
      const steer = action === "steer";
      await api.post(`/api/sessions/${sessionId}/${action}`, steer ? { text: text.trim() } : {});
      if (steer) { setSaved(text.trim()); setText(""); }
      if (!steer) setRequestedAt(latestIdea ?? "");
      setFeedback(steer ? "Helper told." : "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send request.");
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent): void {
    event.preventDefault();
    if (text.trim()) void send("steer");
  }

  return (
    <form className="steer-form" onSubmit={submit}>
      <input aria-label="Tell the helper" placeholder="Tell the helper, e.g. more silly, no fighting" maxLength={500} value={text} disabled={busy}
        onChange={(event) => setText(event.target.value)} />{" "}
      <button type="submit" hidden={!text.trim()} disabled={busy || !text.trim()}>Send note</button>{" "}
      <button type="button" disabled={busy} onClick={() => void send("suggest-now")}>{busy ? "Working..." : "Give me an idea"}</button>
      {waiting && <p role="status">Waiting for the next idea...</p>}
      {saved && <p>Helper told: {saved}</p>}
      {feedback && <p role="status">{feedback}</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
