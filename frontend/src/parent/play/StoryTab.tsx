// The state panel of the Play page: the adventure seed (read only), then the scene, the activity,
// the NPCs and the enemies, each settable by hand. POST /api/sessions/{sid}/state with
// {op, title?, name?, detail?}. Only the scene title reaches the children; every detail, the
// activity and the cast stay on this page.

import { useEffect, useState } from "react";
import type { FormEvent, JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { PLAY_LIMITS } from "../../shared/types";
import type {
  AdventureSeed,
  Suggestion,
  CastMember,
  GameState,
  StateOpBody,
  TitleDetail,
  VersionResponse,
} from "../../shared/types";

export interface StoryTabProps {
  api: ApiClient;
  sessionId: string;
  state: GameState;
  draft: Suggestion | null;
  clearDraft: () => void;
  seed: AdventureSeed | null | undefined;
  onChanged: () => void;
}

type Send = (body: StateOpBody) => Promise<boolean>;

const SEED_FIELDS: ReadonlyArray<[keyof AdventureSeed, string]> = [
  ["setting", "Setting"],
  ["terrain", "Terrain"],
  ["inhabitants", "Who lives there"],
  ["difficulty", "Difficulty"],
  ["creature", "Main creature"],
];

const BOX_STYLE = { border: "1px solid #ccc", borderRadius: 8, padding: 12, marginBottom: 12 };

function SeedSummary(props: { seed: AdventureSeed | null | undefined }): JSX.Element {
  const answered = SEED_FIELDS.filter(([key]) => {
    const value = props.seed?.[key];
    return typeof value === "string" && value !== "";
  });
  return (
    <div data-testid="play-seed" style={BOX_STYLE}>
      <h3 style={{ margin: "0 0 8px" }}>Adventure seed</h3>
      {answered.length === 0 ? (
        <p style={{ margin: 0, color: "#777" }}>No seed for this session.</p>
      ) : (
        <dl style={{ margin: 0, display: "grid", gridTemplateColumns: "auto 1fr", gap: 4 }}>
          {answered.map(([key, label]) => (
            <div key={key} style={{ display: "contents" }}>
              <dt style={{ fontWeight: 600 }}>{label}</dt>
              <dd data-testid={`seed-${key}`} style={{ margin: 0 }}>
                {props.seed?.[key]}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

interface TitleDetailFormProps {
  kind: "scene" | "activity";
  draft: Suggestion | null;
  current: TitleDetail;
  send: Send;
  busy: boolean;
}

function TitleDetailForm(props: TitleDetailFormProps): JSX.Element {
  const { kind, current, send, busy } = props;
  const [title, setTitle] = useState("");
  const [detail, setDetail] = useState("");
  useEffect(() => {
    if (props.draft) { setTitle(props.draft.title); setDetail(props.draft.detail); }
  }, [props.draft]);
  const heading = kind === "scene" ? "Scene" : "Activity";

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    const body: StateOpBody = { op: kind === "scene" ? "set_scene" : "set_activity", title };
    if (detail.trim() !== "") body.detail = detail;
    if (await send(body)) {
      setTitle("");
      setDetail("");
    }
  }

  return (
    <div style={BOX_STYLE}>
      <h3 style={{ margin: "0 0 8px" }}>{heading}</h3>
      <p data-testid={`current-${kind}`} style={{ margin: "0 0 8px" }}>
        {current.title === "" ? <em>Not set yet</em> : <strong>{current.title}</strong>}
        {current.detail !== "" && <span>: {current.detail}</span>}
        {kind === "scene" && <small style={{ color: "#777" }}> (the children see the title)</small>}
      </p>
      <form onSubmit={(e) => void submit(e)}>
        <input
          aria-label={`${heading} title`}
          data-testid={`${kind}-title-input`}
          placeholder="Title"
          value={title}
          maxLength={PLAY_LIMITS.title}
          onChange={(e) => setTitle(e.target.value)}
        />{" "}
        <input
          aria-label={`${heading} detail`}
          data-testid={`${kind}-detail-input`}
          placeholder="Detail (only you see it)"
          value={detail}
          maxLength={PLAY_LIMITS.detail}
          onChange={(e) => setDetail(e.target.value)}
        />{" "}
        <button type="submit" data-testid={`set-${kind}`} disabled={busy || title.trim() === ""}>
          Set {kind}
        </button>
      </form>
    </div>
  );
}

interface CastSectionProps {
  kind: "npc" | "enemy";
  draft: Suggestion | null;
  members: CastMember[];
  send: Send;
  busy: boolean;
}

function CastSection(props: CastSectionProps): JSX.Element {
  const { kind, members, send, busy } = props;
  const [name, setName] = useState("");
  const [detail, setDetail] = useState("");
  useEffect(() => {
    if (props.draft) { setName(props.draft.title); setDetail(props.draft.detail); }
  }, [props.draft]);
  const heading = kind === "npc" ? "NPCs" : "Enemies";
  const noun = kind === "npc" ? "NPC" : "enemy";

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    const body: StateOpBody = { op: kind === "npc" ? "add_npc" : "add_enemy", name };
    if (detail.trim() !== "") body.detail = detail;
    if (await send(body)) {
      setName("");
      setDetail("");
    }
  }

  return (
    <div style={BOX_STYLE}>
      <h3 style={{ margin: "0 0 8px" }}>{heading}</h3>
      {members.length === 0 ? (
        <p style={{ margin: "0 0 8px", color: "#777" }}>None yet.</p>
      ) : (
        <ul data-testid={`${kind}-list`} style={{ margin: "0 0 8px", paddingLeft: 18 }}>
          {members.map((member, index) => (
            <li key={member.name} data-testid={`${kind}-${index}`}>
              <strong>{member.name}</strong>
              {member.detail !== "" && <span>: {member.detail}</span>}{" "}
              <button
                type="button"
                data-testid={`remove-${kind}-${index}`}
                aria-label={`Remove ${member.name}`}
                disabled={busy}
                onClick={() =>
                  void send({ op: kind === "npc" ? "remove_npc" : "remove_enemy", name: member.name })
                }
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={(e) => void submit(e)}>
        <input
          aria-label={`New ${noun} name`}
          data-testid={`${kind}-name-input`}
          placeholder="Name"
          value={name}
          maxLength={PLAY_LIMITS.name}
          onChange={(e) => setName(e.target.value)}
        />{" "}
        <input
          aria-label={`New ${noun} detail`}
          data-testid={`${kind}-detail-input`}
          placeholder="Detail"
          value={detail}
          maxLength={PLAY_LIMITS.detail}
          onChange={(e) => setDetail(e.target.value)}
        />{" "}
        <button type="submit" data-testid={`add-${kind}`} disabled={busy || name.trim() === ""}>
          Add {noun}
        </button>
      </form>
    </div>
  );
}

export function StoryTab(props: StoryTabProps): JSX.Element {
  const { api, sessionId, state, seed, onChanged } = props;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const send: Send = async (body) => {
    setError(null);
    setBusy(true);
    try {
      await api.post<VersionResponse>(`/api/sessions/${sessionId}/state`, body);
      if (props.draft && body.op.endsWith("_" + props.draft.kind)) props.clearDraft();
      onChanged();
      return true;
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "could not save");
      return false;
    } finally {
      setBusy(false);
    }
  };

  return (
    <section data-testid="state-panel">
      <h2 style={{ fontSize: 20 }}>The story so far</h2>
      <SeedSummary seed={seed} />
      {props.draft && props.draft.kind !== "action_set" && <p>Draft &mdash; not on the screens yet</p>}
      {error !== null && (
        <p role="alert" data-testid="state-error" style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
      <TitleDetailForm kind="scene" draft={props.draft?.kind === "scene" ? props.draft : null} current={state.scene} send={send} busy={busy} />
      <TitleDetailForm kind="activity" draft={props.draft?.kind === "activity" ? props.draft : null} current={state.activity} send={send} busy={busy} />
      <CastSection kind="npc" draft={props.draft?.kind === "npc" ? props.draft : null} members={state.npcs} send={send} busy={busy} />
      <CastSection kind="enemy" draft={props.draft?.kind === "enemy" ? props.draft : null} members={state.enemies} send={send} busy={busy} />
    </section>
  );
}
