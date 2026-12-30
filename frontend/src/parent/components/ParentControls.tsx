// Both microphone switches read one confirmed settings snapshot and share one pending write.
import { useCallback, useEffect, useRef, useState } from "react";
import type { JSX } from "react";

import { isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { SettingsPanel } from "./SettingsPanel";
import type { PauseField, SettingsSnapshot, SettingsValues } from "./SettingsPanel";
import { TranscriptPane } from "./TranscriptPane";

interface ParentControlsProps {
  api: ApiClient;
  sessionOpen: boolean;
  transcriptSessionId?: string;
  revision?: number;
}

export function ParentControls({
  api, sessionOpen, transcriptSessionId, revision = 0,
}: ParentControlsProps): JSX.Element {
  const [open, setOpen] = useState(false);
  const [snapshot, setSnapshot] = useState<SettingsSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [micChanges, setMicChanges] = useState(0);
  const writing = useRef(false);
  const deferredRead = useRef(false);
  const [readRevision, setReadRevision] = useState(0);
  const read = useRef<AbortController | null>(null);

  const refresh = useCallback(async (): Promise<void> => {
    if (writing.current) {
      deferredRead.current = true;
      return;
    }
    read.current?.abort();
    const controller = new AbortController();
    read.current = controller;
    try {
      const data = await api.get<SettingsSnapshot>("/api/settings", { signal: controller.signal });
      if (!controller.signal.aborted) {
        setSnapshot(data);
        setError((message) => message === "Could not load settings." ? "" : message);
      }
    } catch (err) {
      if (!controller.signal.aborted && !isAbortError(err)) setError((message) => message || "Could not load settings.");
    }
  }, [api]);

  useEffect(() => {
    if (!open && !transcriptSessionId) return;
    void refresh();
    window.addEventListener("focus", refresh);
    // Other devices can change the silent picture and suggestion switches without a socket notice.
    const timer = open ? window.setInterval(refresh, 5000) : undefined;
    return () => {
      read.current?.abort();
      window.removeEventListener("focus", refresh);
      window.clearInterval(timer);
    };
  }, [open, transcriptSessionId, revision, readRevision, refresh]);

  async function write(patch: Record<string, unknown>): Promise<boolean> {
    if (writing.current) return false;
    writing.current = true;
    read.current?.abort();
    setBusy(true);
    setError("");
    try {
      const { values } = await api.request<{ values: SettingsValues }>("/api/settings", {
        method: "PUT", body: JSON.stringify(patch),
      });
      setSnapshot((current) => current && { ...current, values });
      if ("mic_paused" in patch) setMicChanges((count) => count + 1);
      return true;
    } catch (err) {
      // A lost reply can hide a write the server already applied.
      deferredRead.current = true;
      setError("Could not change settings." + (err instanceof Error ? " " + err.message : ""));
      return false;
    } finally {
      writing.current = false;
      setBusy(false);
      if (deferredRead.current) {
        deferredRead.current = false;
        setReadRevision((count) => count + 1);
      }
    }
  }

  function pause(field: PauseField, value: boolean): void {
    void write({ [field]: value });
  }

  return (
    <>
      <section aria-label="Game settings" style={{ maxWidth: 640, margin: "8px auto", padding: 8 }}>
        <button type="button" aria-expanded={open} disabled={busy}
          onClick={() => { setError(""); setOpen(!open); }}>Settings</button>
        {error && <p role="alert">{error}</p>}
        {open && !snapshot && !error && <p>Loading settings...</p>}
        {open && snapshot && (
          <SettingsPanel snapshot={snapshot} busy={busy} sessionOpen={sessionOpen}
            onPause={pause} onSave={write} />
        )}
      </section>
      {transcriptSessionId && (
        <TranscriptPane api={api} sid={transcriptSessionId} revision={revision + micChanges}
          paused={snapshot?.values.mic_paused ?? null} busy={busy}
          onPause={(value) => pause("mic_paused", value)} />
      )}
    </>
  );
}
