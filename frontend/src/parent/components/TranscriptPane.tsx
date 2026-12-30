// Live parent transcript and microphone status for the open session.
import { useEffect, useState } from "react";
import type { JSX } from "react";
import { isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { MicPause } from "./MicPause";

interface Snapshot { mic_paused: boolean; status: string; lines: { ts: string; text: string; confidence: number }[] }

interface TranscriptPaneProps {
  api: ApiClient;
  sid: string;
  revision: number;
  paused: boolean | null;
  busy: boolean;
  onPause: (value: boolean) => void;
}

export function TranscriptPane({
  api, sid, revision, paused, busy, onPause,
}: TranscriptPaneProps): JSX.Element {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    api.get<Snapshot>(`/api/sessions/${sid}/transcript`, { signal: controller.signal })
      .then((value) => { setSnapshot(value); setError(""); })
      .catch((err: unknown) => { if (!isAbortError(err)) setError("Could not load the transcript."); });
    return () => controller.abort();
  }, [api, sid, revision]);
  return <section aria-label="Transcript">
    <h2>Live transcript</h2>
    <MicPause paused={paused} busy={busy} onPause={onPause} />
    <p role="status">{paused ? "Not listening" : snapshot?.status}</p>
    {error && <p role="alert">{error}</p>}
    <ol>{snapshot?.lines?.map((line, i) => <li key={i}>{line.text}</li>)}</ol>
  </section>;
}
