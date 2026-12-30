import { useEffect, useState } from "react";
import { isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { MicPause } from "./MicPause";

interface Snapshot { mic_paused: boolean; status: string; lines: { ts: string; text: string; confidence: number }[] }

export function TranscriptPane({ api, sid, revision }: { api: ApiClient; sid: string; revision: number }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");
  const [changes, setChanges] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    api.get<Snapshot>(`/api/sessions/${sid}/transcript`, { signal: controller.signal })
      .then((value) => { setSnapshot(value); setError(""); })
      .catch((err: unknown) => { if (!isAbortError(err)) setError("Could not load the transcript."); });
    return () => controller.abort();
  }, [api, sid, revision, changes]);
  return <section aria-label="Transcript">
    <h2>Live transcript</h2>
    <MicPause api={api} paused={snapshot?.mic_paused ?? null} onChanged={() => setChanges(n => n + 1)} />
    <p role="status">{snapshot?.status}</p>
    {error && <p role="alert">{error}</p>}
    <ol>{snapshot?.lines?.map((line, i) => <li key={i}>{line.text}</li>)}</ol>
  </section>;
}
