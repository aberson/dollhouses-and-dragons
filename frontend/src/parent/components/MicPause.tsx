import { useState } from "react";
import type { ApiClient } from "../../shared/api";

interface Props { api: ApiClient; paused: boolean | null; onChanged: () => void }

export function MicPause({ api, paused, onChanged }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function toggle() {
    setBusy(true);
    setError("");
    try {
      await api.request("/api/settings", {
        method: "PUT", body: JSON.stringify({ mic_paused: !paused }),
      });
      onChanged();
    } catch {
      setError("Could not change the microphone setting.");
    } finally {
      setBusy(false);
    }
  }
  return <>
    <button type="button" aria-pressed={paused === true} disabled={busy || paused == null}
      onClick={toggle} style={{ padding: "12px 20px", fontSize: "1.2rem" }}>
      {paused ? "Resume microphone" : "Pause microphone"}
    </button>
    {error && <p role="alert">{error}</p>}
  </>;
}
