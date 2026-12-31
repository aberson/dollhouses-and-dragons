import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import type { ApiClient } from "../../shared/api";
import type { ParentView } from "../../shared/types";
import type { SettingsSnapshot, SettingsValues } from "../components/SettingsPanel";
import { SteerBox } from "../components/SteerBox";

const paceSettings = {
  Off: { suggest_interval_s: 60, drip_interval_s: 15, suggestions_paused: true },
  Calm: { suggest_interval_s: 180, drip_interval_s: 45, suggestions_paused: false },
  Normal: { suggest_interval_s: 60, drip_interval_s: 15, suggestions_paused: false },
  Busy: { suggest_interval_s: 30, drip_interval_s: 5, suggestions_paused: false },
};

export function waitingCount(view: ParentView): number {
  return view.suggestions.filter(s => s.kind !== "character").length
    + view.state.pending_images.length + view.state.open_jobs.length;
}

interface Props { api: ApiClient; view: ParentView; children: ReactNode }

export function WaitingTray({ api, view, children }: Props) {
  const [values, setValues] = useState<SettingsValues | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    api.get<SettingsSnapshot>("/api/settings", { signal: controller.signal })
      .then(snapshot => { if (!controller.signal.aborted) setValues(snapshot.values); })
      .catch(() => {});
    return () => controller.abort();
  }, [api, view.session.id, view.state.version]);
  async function change(patch: Partial<SettingsValues>) {
    setBusy(true);
    setError("");
    try {
      const result = await api.request<{ values: SettingsValues }>("/api/settings", {
        method: "PUT", body: JSON.stringify(patch),
      });
      setValues(result.values);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update pacing.");
    } finally {
      setBusy(false);
    }
  }

  return <aside className="play-tray" aria-label="Waiting for you">
    <h2>Waiting for you · {waitingCount(view)}</h2>
    <fieldset disabled={busy}><legend>Ideas</legend>
      {(Object.keys(paceSettings) as (keyof typeof paceSettings)[]).map(label => {
        const preset = paceSettings[label];
        const active = label === "Off" ? values?.suggestions_paused :
          values && !values.suggestions_paused && values.suggest_interval_s === preset.suggest_interval_s &&
            values.drip_interval_s === preset.drip_interval_s;
        return <button key={label} aria-pressed={!!active} onClick={() => void change(preset)}>{label}</button>;
      })}
    </fieldset>
    <fieldset disabled={busy || !values}><legend>Pictures</legend>
      <button aria-pressed={values?.pictures_paused ?? true} onClick={() => void change({ pictures_paused: true })}>When I ask</button>
      <button aria-pressed={values?.pictures_paused === false} onClick={() => void change({ pictures_paused: false })}>
        Every {(values?.picture_interval_s ?? view.session.options.picture_interval_s) / 60} min
      </button>
    </fieldset>
    {error && <p role="alert">{error}</p>}
    <SteerBox api={api} sessionId={view.session.id} latestIdea={view.suggestions[view.suggestions.length - 1]?.id} />
    <div className="tray-items">{children}</div>
  </aside>;
}
