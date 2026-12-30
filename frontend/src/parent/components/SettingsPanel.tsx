// Parent settings use the server's limits and catalog. Save only fields changed in this panel.
import { useEffect, useState } from "react";
import type { FormEvent, JSX } from "react";

import { isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";

const numberFields = {
  suggest_interval_s: "Seconds between suggestion batches",
  drip_interval_s: "Seconds between suggestion cards",
  suggestions_per_call: "Suggestions per batch",
  picture_interval_s: "Seconds between pictures",
} as const;
const pauseFields = {
  suggestions_paused: "Pause suggestions",
  pictures_paused: "Pause pictures",
  mic_paused: "Pause microphone",
} as const;
type NumberField = keyof typeof numberFields;
type PauseField = keyof typeof pauseFields;
type Task = "suggest" | "summary";

interface Model {
  provider: string;
  model: string;
}

interface SettingsValues extends Record<NumberField, number>, Record<PauseField, boolean> {
  text_models: Record<Task, Model>;
}

interface SettingsSnapshot {
  values: SettingsValues;
  limits: Record<NumberField, { min: number; max: number; default: number }>;
  text_model_choices: (Model & { label: string })[];
}

interface SettingsPanelProps {
  api: ApiClient;
  sessionOpen: boolean;
  onSaved: () => void;
}

function modelKey(choice: Model): string {
  return choice.provider + "/" + choice.model;
}

export function SettingsPanel({ api, sessionOpen, onSaved }: SettingsPanelProps): JSX.Element {
  const [open, setOpen] = useState(false);
  const [snapshot, setSnapshot] = useState<SettingsSnapshot | null>(null);
  const [draft, setDraft] = useState<SettingsValues | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    api.get<SettingsSnapshot>("/api/settings", { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setSnapshot(data);
        setDraft(data.values);
      })
      .catch((err: unknown) => {
        if (!isAbortError(err)) setError("Could not load settings.");
      });
    return () => controller.abort();
  }, [api, open]);

  function toggle(): void {
    setOpen(!open);
    setSnapshot(null);
    setDraft(null);
    setError("");
    setFeedback("");
  }

  async function save(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (!snapshot || !draft) return;
    const patch: Record<string, unknown> = {};
    for (const key of Object.keys(numberFields) as NumberField[]) {
      if (draft[key] !== snapshot.values[key]) patch[key] = draft[key];
    }
    for (const key of Object.keys(pauseFields) as PauseField[]) {
      if (draft[key] !== snapshot.values[key]) patch[key] = draft[key];
    }
    const changes: Partial<Record<Task, Model>> = {};
    for (const task of ["suggest", "summary"] as const) {
      if (modelKey(draft.text_models[task]) !== modelKey(snapshot.values.text_models[task])) {
        changes[task] = draft.text_models[task];
      }
    }
    if (Object.keys(changes).length) patch.text_models = changes;

    setBusy(true);
    setError("");
    setFeedback("");
    try {
      const { values } = await api.request<{ values: SettingsValues }>("/api/settings", {
        method: "PUT", body: JSON.stringify(patch),
      });
      setSnapshot({ ...snapshot, values });
      setDraft(values);
      setFeedback("Settings saved.");
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Game settings" style={{ maxWidth: 640, margin: "8px auto", padding: 8 }}>
      <button type="button" aria-expanded={open} disabled={busy} onClick={toggle}>Settings</button>
      {open && !draft && !error && <p>Loading settings...</p>}
      {open && error && <p role="alert">{error}</p>}
      {open && snapshot && draft && (
        <form onSubmit={(event) => void save(event)} onChange={() => setFeedback("")}>
          <fieldset disabled={busy}>
            <legend>Pacing</legend>
            {(Object.keys(numberFields) as NumberField[]).map((key) => {
              const { min, max } = snapshot.limits[key];
              return (
                <div key={key}>
                  <label>{numberFields[key]}{" "}
                    <input type="range" min={min} max={max} step={1} value={draft[key]}
                      disabled={key === "picture_interval_s" && !sessionOpen}
                      onChange={(event) => setDraft({ ...draft, [key]: event.target.valueAsNumber })} />
                  </label>{" "}<output>{draft[key]}</output>
                </div>
              );
            })}
          </fieldset>
          <fieldset disabled={busy}>
            <legend>Pause controls</legend>
            {(Object.keys(pauseFields) as PauseField[]).map((key) => (
              <div key={key}>
                <label><input type="checkbox" checked={draft[key]}
                  onChange={(event) => setDraft({ ...draft, [key]: event.target.checked })} />
                  {pauseFields[key]}
                </label>
                {key === "suggestions_paused" && (
                  <p>Pausing drops unreleased cards. Cards already shown keep their countdown.
                    After resuming, say something new, send a steering note, or press Suggest now.</p>
                )}
              </div>
            ))}
          </fieldset>
          <fieldset disabled={busy}>
            <legend>Text models</legend>
            {(["suggest", "summary"] as const).map((task) => (
              <label key={task} style={{ display: "block" }}>
                {task === "suggest" ? "Suggestion model" : "Summary model"}{" "}
                <select
                  value={modelKey(draft.text_models[task])}
                  onChange={(event) => {
                    const choice = snapshot.text_model_choices.find(
                      (item) => modelKey(item) === event.target.value,
                    );
                    if (choice) {
                      setDraft({
                        ...draft,
                        text_models: {
                          ...draft.text_models,
                          [task]: { provider: choice.provider, model: choice.model },
                        },
                      });
                    }
                  }}
                >
                  {snapshot.text_model_choices.map((choice) => (
                    <option key={modelKey(choice)} value={modelKey(choice)}>{choice.label}</option>
                  ))}
                </select>
              </label>
            ))}
          </fieldset>
          <button type="submit" disabled={busy}>Save settings</button>
          {feedback && <p role="status">{feedback}</p>}
        </form>
      )}
    </section>
  );
}
