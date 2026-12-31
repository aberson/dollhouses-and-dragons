import { useState } from "react";
import type { JSX } from "react";
import { sessionImagePath } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { PendingImage } from "../../shared/types";
import { Elapsed, Picture } from "./PendingPictures";

interface Props {
  api: ApiClient;
  campaignId: string;
  sessionId: string;
  pending: PendingImage[];
  onChanged: () => void;
}

export function PregenerateBox({ api, campaignId, sessionId, pending, onChanged }: Props): JSX.Element {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const titles = text.split("\n").map((line) => line.trim()).filter(Boolean);
  const base = `/api/campaigns/${campaignId}/shelf`;

  async function run(path: string, generate = false): Promise<void> {
    setBusy(true);
    try {
      await api.post(base + path, generate ? { titles } : {});
      if (generate) setText("");
      setMessage(generate ? "Pictures queued." : "");
      onChanged();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Could not update the shelf");
    } finally {
      setBusy(false);
    }
  }

  return <section aria-label="Prepare shelf pictures">
    <h2>Prepare shelf pictures</h2>
    <label>Picture titles (one per line, up to 12)
      <textarea value={text} onChange={(event) => setText(event.target.value)} />
    </label>
    <button disabled={busy || titles.length === 0 || titles.length > 12}
      onClick={() => void run("/pregenerate", true)}>Generate pictures</button>
    {message && <p role="status">{message}</p>}
    {pending.filter((p) => p.purpose === "shelf").map((p) => <div key={p.image_id}>
      <Picture api={api} path={sessionImagePath(campaignId, sessionId, p.image_id)}
        alt={p.title ?? "Pending shelf picture"} testId={`shelf-pending-${p.image_id}`} />
      <p>{p.title}{p.requested_at && <> &middot; <Elapsed since={p.requested_at} /></>}
        {p.origin === "timer" && " \u00b7 made by the timer"}</p>
      <button disabled={busy} onClick={() => void run(`/${p.image_id}/approve`)}>Approve {p.title} for shelf</button>
      <button disabled={busy} onClick={() => void run(`/${p.image_id}/reject`)}>Reject {p.title}</button>
    </div>)}
  </section>;
}
