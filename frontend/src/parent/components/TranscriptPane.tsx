// Live parent transcript and microphone status for the open session.
import { useEffect, useState } from "react";
import type { JSX } from "react";
import { isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";


interface Snapshot { mic_paused: boolean; status: string; lines: { ts: string; text: string; confidence: number }[] }

export function useTranscript(api: ApiClient, sid: string | undefined, revision: number) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!sid) return;
    const controller = new AbortController();
    api.get<Snapshot>(`/api/sessions/${sid}/transcript`, { signal: controller.signal })
      .then((value) => { setSnapshot(value); setError(""); })
      .catch((err: unknown) => { if (!isAbortError(err)) setError("Could not load the transcript."); });
    return () => controller.abort();
  }, [api, sid, revision]);
  return { status: snapshot?.status ?? "Checking microphone", lines: snapshot?.lines ?? [], error };
}

export function TranscriptPane({ transcript }: { transcript: ReturnType<typeof useTranscript> }): JSX.Element {
  return <section aria-label="Transcript">
    <h2>Live transcript</h2>
    <p role="status">{transcript.status}</p>
    {transcript.error && <p role="alert">{transcript.error}</p>}
    <ol>{transcript.lines.map((line, i) => <li key={i}>{line.text}</li>)}</ol>
  </section>;
}
