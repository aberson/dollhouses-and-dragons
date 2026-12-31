// The large microphone switch reflects the same confirmed value as the settings panel.
import { useEffect, useState } from "react";
import type { JSX } from "react";

interface MicPauseProps {
  paused: boolean | null;
  busy: boolean;
  lastHeard?: string;
  label?: string;
  statusDetail?: string;
  enabled?: boolean;
  onPause: (value: boolean) => void;
}

export function MicPause({ paused, busy, onPause, label, statusDetail, lastHeard, enabled = true }: MicPauseProps): JSX.Element {
  const [now, setNow] = useState(Date.now);
  const listening = label === "Listening";
  useEffect(() => {
    if (!lastHeard || !listening) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [lastHeard, listening]);
  return (
    <button type="button" aria-pressed={paused === true} disabled={!enabled || busy || paused === null}
      onClick={() => onPause(!paused)} title={statusDetail} className="mic-chip" data-listening={listening} data-failed={label === "Microphone not working"}>
      {label ?? (paused ? "Resume microphone" : "Pause microphone")}
      {listening && lastHeard && <> · {Math.max(0, Math.floor((now - Date.parse(lastHeard)) / 1000))} s ago</>}
    </button>
  );
}
