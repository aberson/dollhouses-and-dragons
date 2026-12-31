import { useState } from "react";
import type { JSX } from "react";

import type { ApiClient } from "../../shared/api";
import type { GameState, Participant } from "../../shared/types";

interface Props {
  api: ApiClient;
  sessionId: string;
  state: GameState;
  onChanged: () => void;
}

const key = (who: Participant) => who.kind + "/" + who.id;

export function TurnOrderTab({ api, sessionId, state, onChanged }: Props): JSX.Element {
  const [draft, setDraft] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const participants: Participant[] = [
    ...state.players.map(p => ({ kind: "seat" as const, id: p.seat })),
    ...state.enemies.map(e => ({ kind: "enemy" as const, id: e.name })),
  ];
  const byKey = new Map(participants.map(p => [key(p), p]));
  const selected = draft.filter(id => byKey.has(id));
  const encounter = state.encounter;
  const name = (p: Participant) => {
    const player = p.kind === "seat" && state.players.find(s => s.seat === p.id);
    return player ? player.name ?? player.label : p.id;
  };

  async function submit(): Promise<void> {
    setBusy(true);
    setError("");
    try {
      const body = { op: "start", order: selected.map(id => byKey.get(id)!) };
      await api.post(`/api/sessions/${sessionId}/encounter`, body);
      setDraft([]);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change encounter");
    } finally {
      setBusy(false);
    }
  }

  return <section aria-label="Turn order">
    <fieldset disabled={busy}>
      {encounter ? <>
        <p>Current turn: <strong>{name(encounter.order[encounter.index])}</strong></p>
        <ol>{encounter.order.map(p => <li key={key(p)}>{name(p)}</li>)}</ol>
        <p>Use Next or End turns in the Now bar.</p>
      </> : <>
        <legend>Choose participants in turn order</legend>
        {participants.filter(p => !selected.includes(key(p))).map(p =>
          <button key={key(p)} onClick={() => setDraft([...selected, key(p)])}>Add {name(p)}</button>
        )}
        <ol>{selected.map((id, index) => <li key={id}>
          {name(byKey.get(id)!)}{" "}
          <button disabled={index === 0} aria-label={`Move ${name(byKey.get(id)!)} earlier`}
            onClick={() => {
              const next = [...selected];
              [next[index - 1], next[index]] = [next[index], next[index - 1]];
              setDraft(next);
            }}>Earlier</button>{" "}
          <button aria-label={`Remove ${name(byKey.get(id)!)} from order`}
            onClick={() => setDraft(selected.filter(p => p !== id))}>Remove</button>
        </li>)}</ol>
        <button disabled={selected.length === 0} onClick={() => void submit()}>Start turns</button>
      </>}
    </fieldset>
    {error && <p role="alert">{error}</p>}
  </section>;
}

export function ActiveTurns({ api, sessionId, state, onChanged }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const encounter = state.encounter;
  if (!encounter) return null;
  const next = encounter.order[(encounter.index + 1) % encounter.order.length];
  const player = next.kind === "seat" && state.players.find(p => p.seat === next.id);
  async function advance(op: "next" | "end") {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/sessions/${sessionId}/encounter`, { op });
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change turns.");
    } finally { setBusy(false); }
  }
  return <div className="turn-actions">
    <button className="primary" disabled={busy} onClick={() => void advance("next")}>Next: {player ? player.name ?? player.label : next.id}</button>
    <button disabled={busy} onClick={() => void advance("end")}>End turns</button>
    {error && <p role="alert">{error}</p>}
  </div>;
}
