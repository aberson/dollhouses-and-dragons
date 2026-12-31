// Setup page: create or pick a campaign, then create a session by answering the setup questions
// (whisper, number of players, view mode, picture interval and the optional adventure seed).
// Shown while no session is open. POST /api/campaigns and POST /api/campaigns/{cid}/sessions;
// the server's refusal (for example 422 for invalid options) is shown as it says.

import { useEffect, useState } from "react";
import type { FormEvent, JSX } from "react";

import { ApiError, isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type {
  AdventureSeed,
  CampaignSummary,
  Difficulty,
  SessionOptions,
  ViewMode,
} from "../../shared/types";

// Mirrors src/dnd/config.py MIN_PLAYERS / MAX_PLAYERS / DEFAULT_PICTURE_INTERVAL_S.
export const MIN_PLAYERS = 1;
export const MAX_PLAYERS = 8;
export const DEFAULT_PICTURE_INTERVAL_S = 300;
const SEED_MAX = 200;
const NAME_MAX = 100;

export interface SetupForm {
  name: string | null;
  whisper: boolean;
  players: number;
  viewMode: ViewMode;
  pictureIntervalS: number;
  setting: string;
  terrain: string;
  inhabitants: string;
  difficulty: Difficulty | "";
  creature: string;
}

export const DEFAULT_FORM: SetupForm = {
  name: null,
  whisper: true,
  players: 2,
  viewMode: "per-child",
  pictureIntervalS: DEFAULT_PICTURE_INTERVAL_S,
  setting: "",
  terrain: "",
  inhabitants: "",
  difficulty: "",
  creature: "",
};

// The section 6 `options` for a form: blank seed fields are left out, and no seed at all when
// every field is blank.
export function optionsFromForm(form: SetupForm): SessionOptions {
  const seed: AdventureSeed = {};
  const text = (value: string) => value.trim();
  if (text(form.setting)) seed.setting = text(form.setting);
  if (text(form.terrain)) seed.terrain = text(form.terrain);
  if (text(form.inhabitants)) seed.inhabitants = text(form.inhabitants);
  if (form.difficulty !== "") seed.difficulty = form.difficulty;
  if (text(form.creature)) seed.creature = text(form.creature);
  const options: SessionOptions = {
    whisper: form.whisper,
    players: form.players,
    view_mode: form.viewMode,
    picture_interval_s: form.pictureIntervalS,
  };
  if (Object.keys(seed).length > 0) options.seed = seed;
  return options;
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  return err instanceof Error ? err.message : "something went wrong";
}

export interface SetupProps {
  api: ApiClient;
  // A session was created: the page re-reads the current session (and moves to the lobby).
  onSessionCreated: () => void;
}


export function Setup(props: SetupProps): JSX.Element {
  const { api, onSessionCreated } = props;
  const [campaigns, setCampaigns] = useState<CampaignSummary[] | null>(null);
  const [campaignId, setCampaignId] = useState<string | null>(null);
  const [newCampaign, setNewCampaign] = useState("");
  const [form, setForm] = useState<SetupForm>(DEFAULT_FORM);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const aborter = new AbortController();
    api
      .get<CampaignSummary[]>("/api/campaigns", { signal: aborter.signal })
      .then((list) => {
        setCampaigns(list);
        if (list.length === 1) setCampaignId(list[0]!.id);
      })
      .catch((err: unknown) => {
        if (!isAbortError(err)) setError(errorText(err));
      });
    return () => aborter.abort();
  }, [api]);

  const update = <K extends keyof SetupForm>(key: K, value: SetupForm[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  async function createCampaign(e: FormEvent): Promise<void> {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const created = await api.post<{ id: string; name: string }>("/api/campaigns", {
        name: newCampaign,
      });
      setCampaigns((prev) => [...(prev ?? []), { ...created, sessions: 0 }]);
      setCampaignId(created.id);
      setNewCampaign("");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const chosen = campaigns?.find((c) => c.id === campaignId) ?? null;
  const name = form.name ?? `Session ${(chosen?.sessions ?? 0) + 1}`;

  async function createSession(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (campaignId === null) return;
    setError(null);
    setBusy(true);
    try {
      await api.post<{ id: string }>(`/api/campaigns/${campaignId}/sessions`, {
        name,
        options: optionsFromForm(form),
      });
      onSessionCreated();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section data-testid="setup-page" className="parent-page">
      <h1 style={{ fontSize: 24 }}>New session</h1>
      {error !== null && (
        <p role="alert" data-testid="setup-error">
          {error}
        </p>
      )}

      <div className="setup-columns">
        <div className="card-stack">
          <section className="play-card">
            <h2>Campaigns</h2>
            {campaigns === null ? (
              <p>Loading campaigns...</p>
            ) : (
              <ul data-testid="campaign-list" className="campaign-list">
                {campaigns.map((c) => (
                  <li key={c.id}>
                    <label>
                      <input
                        type="radio"
                        name="campaign"
                        value={c.id}
                        checked={campaignId === c.id}
                        onChange={() => setCampaignId(c.id)}
                      />{" "}
                      <strong>{c.name}</strong> <small>{c.sessions} {c.sessions === 1 ? "session" : "sessions"}</small>
                    </label>
                  </li>
                ))}
              </ul>
            )}
            {campaigns?.length === 0 && <p>Create your first campaign below.</p>}
          </section>
          <form className="play-card card-stack" onSubmit={(e) => void createCampaign(e)}><h2>New campaign</h2>
            <label htmlFor="new-campaign">
              New campaign name
            </label>
            <input
              id="new-campaign"
              data-testid="new-campaign-input"
              value={newCampaign}
              maxLength={NAME_MAX}
              onChange={(e) => setNewCampaign(e.target.value)}
            />{" "}
            <button type="submit" disabled={busy || newCampaign.trim() === ""}>
              Create campaign
            </button>
          </form>

        </div>
        <form className="play-card card-stack" data-testid="session-form" onSubmit={(e) => void createSession(e)}>
          <h2>Session{chosen && ` in ${chosen.name}`}</h2>
          <label>
            <span>Session name</span>
            <input
              data-testid="session-name-input"
              value={name}
              maxLength={NAME_MAX}
              onChange={(e) => update("name", e.target.value)}
            />
          </label>
          <label>
            <span>Number of players</span>
            <input
              type="number"
              data-testid="players-input"
              min={MIN_PLAYERS}
              max={MAX_PLAYERS}
              value={form.players}
              onChange={(e) => update("players", Number(e.target.value))}
            />
          </label>
          <fieldset className="screens">
            <legend>Screens</legend><div className="seg">
            <label>
              <input
                type="radio"
                name="view-mode"
                data-testid="view-mode-per-child"
                checked={form.viewMode === "per-child"}
                onChange={() => update("viewMode", "per-child")}
              />{" "}
              One per child
            </label>{" "}
            <label>
              <input
                type="radio"
                name="view-mode"
                data-testid="view-mode-party"
                checked={form.viewMode === "party"}
                onChange={() => update("viewMode", "party")}
              />{" "}
              One shared screen
            </label></div>
          </fieldset>
          <fieldset className="adventure-fields">
            <legend>Adventure (optional)</legend>
            <label>
              <span>Setting</span>
              <input
                placeholder="A floating castle"
                data-testid="seed-setting-input"
                value={form.setting}
                maxLength={SEED_MAX}
                onChange={(e) => update("setting", e.target.value)}
              />
            </label>
            <label>
              <span>Terrain</span>
              <input
                placeholder="Mossy paths"
                data-testid="seed-terrain-input"
                value={form.terrain}
                maxLength={SEED_MAX}
                onChange={(e) => update("terrain", e.target.value)}
              />
            </label>
            <label>
              <span>Who lives there</span>
              <input
                placeholder="The Velliri"
                data-testid="seed-inhabitants-input"
                value={form.inhabitants}
                maxLength={SEED_MAX}
                onChange={(e) => update("inhabitants", e.target.value)}
              />
            </label>
            <label>
              <span>Difficulty</span>
              <select
                data-testid="seed-difficulty-input"
                value={form.difficulty}
                onChange={(e) => update("difficulty", e.target.value as Difficulty | "")}
              >
                <option value="">(any)</option>
                <option value="gentle">Gentle</option>
                <option value="medium">Medium</option>
                <option value="tricky">Tricky</option>
              </select>
            </label>
            <label>
              <span>Main creature</span>
              <input
                placeholder="A glimble"
                data-testid="seed-creature-input"
                value={form.creature}
                maxLength={SEED_MAX}
                onChange={(e) => update("creature", e.target.value)}
              />
            </label>
          </fieldset>

          <details>
            <summary>More options</summary>
            <label>
              <input
                type="checkbox"
                data-testid="whisper-input"
                checked={form.whisper}
                onChange={(e) => update("whisper", e.target.checked)}
              />{" "}
              Listen to the room (microphone)
            </label>
            <label>
              <span>Seconds between timer pictures</span>
              <input
                type="number"
                data-testid="picture-interval-input"
                min={1}
                value={form.pictureIntervalS}
                onChange={(e) => update("pictureIntervalS", Number(e.target.value))}
              />
            </label>
          </details>
          <button
            type="submit"
            data-testid="create-session"
            disabled={busy || campaignId === null}
            className="primary"
          >
            Create session
          </button>
          {campaignId === null && <span> Pick or create a campaign first.</span>}
        </form>
      </div>
    </section>
  );
}
