// Both microphone switches read one confirmed settings snapshot and share one pending write.
import { useCallback, useEffect, useRef, useState } from "react";
import type { JSX } from "react";

import { isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { SettingsPanel } from "../components/SettingsPanel";
import type { PauseField, SettingsSnapshot, SettingsValues } from "../components/SettingsPanel";
import { HeardTab, useTranscript } from "../play/HeardTab";
import { waitingCount } from "../play/WaitingTray";
import { DevicePopover } from "../play/DevicePopover";
import { MicPause } from "../components/MicPause";
import { seatName } from "../play/AskBox";
import type { ParentView } from "../../shared/types";

interface TopBarProps {
  signOut?: () => void;
  api: ApiClient;
  sessionOpen: boolean;
  transcriptSessionId?: string;
  revision?: number;
  view?: ParentView;
  onEnd?: () => void;
  ending?: boolean;
  endError?: string;
  heard?: ReturnType<typeof useTranscript>;
  onMicChanged?: () => void;
  onDevicesChanged?: () => void;
}

export function TopBar({
  signOut, api, sessionOpen, transcriptSessionId, revision = 0, view, onEnd, ending, endError, heard, onMicChanged, onDevicesChanged,
}: TopBarProps): JSX.Element {
  const [deviceSeat, setDeviceSeat] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [snapshot, setSnapshot] = useState<SettingsSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [micChanges, setMicChanges] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const localTranscript = useTranscript(api, heard ? undefined : transcriptSessionId, revision + micChanges);
  const transcript = heard ?? localTranscript;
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
      if ("mic_paused" in patch) {
        setMicChanges((count) => count + 1);
        onMicChanged?.();
      }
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

  const mic = (
    <MicPause paused={snapshot?.values.mic_paused ?? null} busy={busy}
      label={view ? (!transcriptSessionId ? "Microphone off" : snapshot?.values.mic_paused
        ? "Microphone paused" : transcript.status.startsWith("Not listening") ? "Microphone not working" : transcript.status) : undefined}
      statusDetail={transcript.status} lastHeard={view ? transcript.lines[transcript.lines.length - 1]?.ts : undefined} enabled={!!transcriptSessionId} onPause={(value) => pause("mic_paused", value)} />
  );
  const panel = open && snapshot && (
    <SettingsPanel snapshot={snapshot} busy={busy} sessionOpen={sessionOpen}
      onPause={pause} onSave={write} />
  );
  if (view) {
    const waiting = waitingCount(view);
    return <section className="play-top" aria-label="Play controls">
      <div className="play-id"><strong>Dollhouses and Dragons</strong><span>{view.campaign.name} · {view.session.name}</span></div>
      <nav aria-label="Adventure steps"><span>Home</span> › <span>Get ready</span> › <b aria-current="step">Play</b> › <span>Wrap up</span></nav>
      <div className="play-tools">
        {mic}
        {Object.entries(view.devices).map(([seat, device]) => {
          const player = view.state.players.find((p) => p.seat === seat);
          const label = player ? seatName(player) : "Shared tablet";
          const person = view.child_views[seat]?.me;
          return <DevicePopover person={person} key={seat} api={api} seat={seat} label={label} connected={device.connected}
            open={deviceSeat === seat} refresh={() => onDevicesChanged?.()} toggle={() => {
              setOpen(false); setConfirming(false); setDeviceSeat(deviceSeat === seat ? null : seat);
            }} />;
        })}
        <span className="waiting-count">{waiting} waiting</span>
        <button type="button" aria-expanded={open} disabled={busy}
          onClick={() => { setDeviceSeat(null); setConfirming(false); setOpen(!open); }}>Settings</button>
        <button type="button" disabled={ending} onClick={() => { setDeviceSeat(null); setOpen(false); setConfirming(true); }}>
          End session
        </button>
      </div>
      {open && <section className="play-pop" role="dialog" aria-label="Settings">
        <h2>Settings</h2>
        {panel || (!error && <p>Loading settings...</p>)}
        <button onClick={signOut}>Sign out</button>
        <button onClick={() => setOpen(false)}>Close settings</button>
      </section>}
      {confirming && <section className="play-pop" role="dialog" aria-label="End session">
        <h2>End {view.session.name}?</h2>
        <p>The tablets return to pairing and the story is saved.</p>
        <button className="primary" autoFocus disabled={ending} onClick={() => setConfirming(false)}>
          Keep playing
        </button>
        <button disabled={ending} onClick={onEnd}>{ending ? "Ending session..." : "End the session"}</button>
        {endError && <p role="alert">{endError}</p>}
      </section>}
      {error && <p className="play-status-error" role="alert">{error}</p>}
    </section>;
  }
  return (
    <>
      <section aria-label="Game settings" style={{ maxWidth: 640, margin: "8px auto", padding: 8 }}>
        <button type="button" aria-expanded={open} disabled={busy}
          onClick={() => { setError(""); setOpen(!open); }}>Settings</button>
        {error && <p role="alert">{error}</p>}
        {open && !snapshot && !error && <p>Loading settings...</p>}
        {panel}
      </section>
      {transcriptSessionId && (
        <>{mic}<HeardTab transcript={transcript} /></>
      )}
    </>
  );
}
