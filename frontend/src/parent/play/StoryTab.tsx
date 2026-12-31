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

function SeedSummary({ seed }: { seed: AdventureSeed | null | undefined }) {
  const fields = SEED_FIELDS.filter(([key]) => seed?.[key]);
  return <div className="story-row" data-testid="play-seed"><span>Adventure</span><span>
    {fields.length ? fields.map(([key, label], i) => <span key={key} title={label}>{i > 0 && " · "}<span data-testid={`seed-${key}`}>{seed?.[key]}</span></span>) : "None chosen"}
  </span></div>;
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
  const [editedTitle, setTitle] = useState<string | null>(null);
  const title = editedTitle ?? current.title;
  const [editedDetail, setDetail] = useState<string | null>(null);
  const detail = editedDetail ?? current.detail;
  useEffect(() => {
    if (props.draft) { setTitle(props.draft.title); setDetail(props.draft.detail); }
  }, [props.draft]);
  const heading = kind === "scene" ? "Scene" : "Activity";

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    const body: StateOpBody = { op: kind === "scene" ? "set_scene" : "set_activity", title };
    if (detail.trim() !== "") body.detail = detail;
    if (await send(body)) {
      setTitle(null);
      setDetail(null);
    }
  }

  return (
    <form className="story-row" onSubmit={(e) => void submit(e)}>
        <label htmlFor={kind + "-title"}>{heading}</label>
        <div><input id={kind + "-title"}
          aria-label={`${heading} title`}
          data-testid={`${kind}-title-input`}
          placeholder="Title"
          value={title}
          maxLength={PLAY_LIMITS.title}
          onChange={(e) => setTitle(e.target.value)}
        />{" "}
        {(title !== current.title || detail !== current.detail) && <small className="draft-mark">Not on the screens yet</small>}
        <details><summary>Private note</summary><input
          aria-label={`${heading} detail`}
          data-testid={`${kind}-detail-input`}
          placeholder="Detail (only you see it)"
          value={detail}
          maxLength={PLAY_LIMITS.detail}
          onChange={(e) => setDetail(e.target.value)}
        />{" "}
        </details></div>
        <button type="submit" data-testid={`set-${kind}`} disabled={busy || title.trim() === ""}>
          Set
        </button>
      </form>
  );
}

interface CastSectionProps {
  kind: "npc" | "enemy";
  draft: Suggestion | null;
  send: Send;
  busy: boolean;
}

function CastSection(props: CastSectionProps): JSX.Element {
  const { kind, send, busy } = props;
  const [name, setName] = useState("");
  const [detail, setDetail] = useState("");
  useEffect(() => {
    if (props.draft) { setName(props.draft.title); setDetail(props.draft.detail); }
  }, [props.draft]);

  const noun = kind === "npc" ? "friend" : "silly enemy";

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
  );
}

export function StoryTab(props: StoryTabProps): JSX.Element {
  const { api, sessionId, state, seed, onChanged } = props;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [adding, setAdding] = useState<"npc" | "enemy" | null>(null);
  useEffect(() => {
    if (props.draft?.kind === "npc" || props.draft?.kind === "enemy") setAdding(props.draft.kind);
  }, [props.draft]);
  const send: Send = async (body) => {
    setError(null);
    setBusy(true);
    try {
      await api.post<VersionResponse>(`/api/sessions/${sessionId}/state`, body);
      if (props.draft && body.op.endsWith("_" + props.draft.kind)) props.clearDraft();
      if (body.op.startsWith("add_")) setAdding(null);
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

      {props.draft && props.draft.kind !== "action_set" && <p>Draft &mdash; not on the screens yet</p>}
      {error !== null && (
        <p role="alert" data-testid="state-error" style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
      <TitleDetailForm kind="scene" draft={props.draft?.kind === "scene" ? props.draft : null} current={state.scene} send={send} busy={busy} />
      <TitleDetailForm kind="activity" draft={props.draft?.kind === "activity" ? props.draft : null} current={state.activity} send={send} busy={busy} />
      <div className="story-row"><span>Who is here</span><div>
        {(["npc", "enemy"] as const).map(kind => {
          const members: CastMember[] = kind === "npc" ? state.npcs : state.enemies;
          return (<ul key={kind} data-testid={`${kind}-list`} className="cast-chips">
          {members.map((member, index) => (
            <li key={member.name} data-testid={`${kind}-${index}`}>
              <strong>{member.name}</strong> ({kind === "npc" ? "friend" : "silly enemy"})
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
                ×
              </button>
            </li>
          ))}
        </ul>);
        })}
      </div><button aria-expanded={adding !== null} onClick={() => setAdding(adding ? null : "npc")}>+ Add</button></div>
      {adding && <div className="cast-editor"><select aria-label="Who to add" value={adding} onChange={e => setAdding(e.target.value as "npc" | "enemy")}>
        <option value="npc">Friend</option><option value="enemy">Silly enemy</option></select>
        <CastSection key={adding} kind={adding} draft={props.draft?.kind === adding ? props.draft : null} send={send} busy={busy} />
      </div>}
      <SeedSummary seed={seed} />
    </section>
  );
}
