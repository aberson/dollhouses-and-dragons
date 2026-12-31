// The large microphone switch reflects the same confirmed value as the settings panel.
import type { JSX } from "react";

interface MicPauseProps {
  paused: boolean | null;
  busy: boolean;
  label?: string;
  enabled?: boolean;
  onPause: (value: boolean) => void;
}

export function MicPause({ paused, busy, onPause, label, enabled = true }: MicPauseProps): JSX.Element {
  return (
    <button type="button" aria-pressed={paused === true} disabled={!enabled || busy || paused === null}
      onClick={() => onPause(!paused)} style={{ padding: "12px 20px", fontSize: "1.2rem" }}>
      {label ?? (paused ? "Resume microphone" : "Pause microphone")}
    </button>
  );
}
