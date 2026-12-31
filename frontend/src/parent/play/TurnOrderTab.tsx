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

  async function submit(op: "start" | "next" | "end"): Promise<void> {
    setBusy(true);
    setError("");
    try {
      const body = op === "start" ? { op, order: selected.map(id => byKey.get(id)!) } : { op };
      await api.post(`/api/sessions/${sessionId}/encounter`, body);
      setDraft([]);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change encounter");
    } finally {
      setBusy(false);
    }
  }

  return <section aria-label="Encounter" style={{ border: "1px solid #ccc", padding: 12, marginBottom: 12 }}>
    <h2>Encounter</h2>
    <fieldset disabled={busy}>
      {encounter ? <>
        <p>Current turn: <strong>{name(encounter.order[encounter.index])}</strong></p>
        <ol>{encounter.order.map(p => <li key={key(p)}>{name(p)}</li>)}</ol>
        <button onClick={() => void submit("next")}>Next: {name(encounter.order[(encounter.index + 1) % encounter.order.length])}</button>{" "}
        <button onClick={() => void submit("end")}>End encounter</button>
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
        <button disabled={selected.length === 0} onClick={() => void submit("start")}>Start encounter</button>
      </>}
    </fieldset>
    {error && <p role="alert">{error}</p>}
  </section>;
}
