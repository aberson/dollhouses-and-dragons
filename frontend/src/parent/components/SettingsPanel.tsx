// Parent settings use the server's limits and catalog. Save only fields changed in this panel.
import { useState } from "react";
import type { FormEvent, JSX } from "react";

const numberFields = {
  suggest_interval_s: "Seconds between suggestion batches",
  drip_interval_s: "Seconds between suggestion cards",
  suggestions_per_call: "Suggestions per batch",
  picture_interval_s: "Seconds between timer pictures",
} as const;
const pauseFields = {
  suggestions_paused: "Pause suggestions",
  pictures_paused: "Pause pictures",
  mic_paused: "Pause microphone",
} as const;
type NumberField = keyof typeof numberFields;
export type PauseField = keyof typeof pauseFields;
type PictureRule = "picture_rule_gentle" | "picture_rule_kind_creatures" | "picture_rule_no_words";
type Task = "suggest" | "summary";

interface Model {
  provider: string;
  model: string;
}

export interface SettingsValues extends Record<NumberField, number>, Record<PauseField | PictureRule, boolean> {
  picture_style: string;
  text_models: Record<Task, Model>;
}

export interface SettingsSnapshot {
  picture_style_default: string;
  picture_rules: { key: PictureRule; sentence: string }[];
  picture_style_max: number;
  values: SettingsValues;
  limits: Record<NumberField, { min: number; max: number; default: number }>;
  text_model_choices: (Model & { label: string })[];
}

interface SettingsPanelProps {
  snapshot: SettingsSnapshot;
  sessionOpen: boolean;
  busy: boolean;
  onPause: (field: PauseField, value: boolean) => void;
  onSave: (patch: Record<string, unknown>) => Promise<boolean>;
}

function modelKey(choice: Model): string {
  return choice.provider + "/" + choice.model;
}

export function SettingsPanel({
  snapshot, sessionOpen, busy, onPause, onSave,
}: SettingsPanelProps): JSX.Element {
  const [numbers, setNumbers] = useState<Partial<Record<NumberField, number>>>({});
  const [models, setModels] = useState<Partial<Record<Task, Model>>>({});
  const [feedback, setFeedback] = useState("");

  const [styleDraft, setStyleDraft] = useState<string | null>(null);
  const [styleFeedback, setStyleFeedback] = useState("");
  const style = styleDraft ?? (snapshot.values.picture_style || snapshot.picture_style_default);

  async function saveStyle(value: string): Promise<void> {
    setStyleFeedback("");
    if (await onSave({ picture_style: value })) {
      setStyleDraft(null);
      setStyleFeedback("Picture style saved.");
    }
  }

  async function save(event: FormEvent): Promise<void> {
    event.preventDefault();
    setFeedback("");
    const patch: Record<string, unknown> = { ...numbers };
    if (Object.keys(models).length) patch.text_models = models;
    if (await onSave(patch)) {
      setNumbers({});
      setModels({});
      setFeedback("Settings saved.");
    }
  }

  return (
    <form className="settings-form" onSubmit={(event) => void save(event)} onChange={() => setFeedback("")}>
      <fieldset disabled={busy}>
        <legend>Pacing</legend>
        {(Object.keys(numberFields) as NumberField[]).map((key) => {
          const { min, max } = snapshot.limits[key];
          return (
            <div key={key}>
              <label>{numberFields[key]}{" "}
                <input type="range" min={min} max={max} step={1} value={numbers[key] ?? snapshot.values[key]}
                  disabled={key === "picture_interval_s" && !sessionOpen}
                  onChange={(event) => setNumbers({ ...numbers, [key]: event.target.valueAsNumber })} />
              </label>{" "}<output>{numbers[key] ?? snapshot.values[key]}</output>
            </div>
          );
        })}
      </fieldset>
      <fieldset className="picture-style" disabled={busy}>
        <legend>Picture style</legend>
        <textarea aria-label="Picture style" rows={3} value={style}
          onChange={(event) => { setStyleDraft(event.target.value); setStyleFeedback(""); }} />
        <small>{Array.from(style).length} / {snapshot.picture_style_max} characters</small>
        <div>
          <button type="button" onClick={() => void saveStyle(style)}>Save style</button>
          <button type="button" onClick={() => void saveStyle("")}>Use the built-in style</button>
        </div>
        <h3>Also tell the picture tool</h3>
        {snapshot.picture_rules.map(({ key, sentence }) => (
          <label key={key} className="picture-rule">
            <input type="checkbox" checked={snapshot.values[key]}
              onChange={async (event) => {
                setStyleFeedback("");
                if (await onSave({ [key]: event.target.checked })) setStyleFeedback("Picture rule saved.");
              }} />
            {sentence}
          </label>
        ))}
        {styleFeedback && <p role="status">{styleFeedback}</p>}
      </fieldset>
      <fieldset disabled={busy}>
        <legend>Pause controls</legend>
        {(Object.keys(pauseFields) as PauseField[]).map((key) => (
          <div key={key}>
            <label><input type="checkbox" disabled={key === "pictures_paused" && !sessionOpen} checked={snapshot.values[key]}
              onChange={(event) => onPause(key, event.target.checked)} />
              {pauseFields[key]}
            </label>
            {key === "suggestions_paused" && (
              <p>Pausing drops unreleased cards. Cards already shown still expire.
                After resuming, say something new, use Tell the helper, or press Give me an idea.</p>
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
              value={modelKey(models[task] ?? snapshot.values.text_models[task])}
              onChange={(event) => {
                const choice = snapshot.text_model_choices.find(
                  (item) => modelKey(item) === event.target.value,
                );
                if (choice) {
                  setModels({ ...models, [task]: { provider: choice.provider, model: choice.model } });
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
  );
}
