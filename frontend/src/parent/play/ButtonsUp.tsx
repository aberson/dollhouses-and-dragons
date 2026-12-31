// The picks panel of the Play page: the buttons on screen, each seat's pick (the shared screen's
// pick on a party session), and Resolve: the parent writes the outcome, which is logged and
// clears the buttons from every child screen.
// POST /api/sessions/{sid}/action-sets/{id}/resolve {outcome}.

import { useState } from "react";
import type { JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { PLAY_LIMITS } from "../../shared/types";
import type { ParentActionSet, Player, VersionResponse, ViewMode } from "../../shared/types";
import { seatName } from "./AskBox";
import { PARTY_SEAT } from "../components/PairingCodes";

interface ButtonsUpProps {
  api: ApiClient;
  sessionId: string;
  actionSet: ParentActionSet | null;
  players: Player[];
  viewMode: ViewMode;
  onChanged: () => void;
}

interface PickRow {
  seat: string;
  who: string;
}

// The seats that can pick on this set, then any other seat that has picked.
export function pickRows(
  actionSet: ParentActionSet,
  players: Player[],
  viewMode: ViewMode,
): PickRow[] {
  const rows: PickRow[] =
    viewMode === "party"
      ? [{ seat: PARTY_SEAT, who: "Shared screen" }]
      : players
          .filter((p) => actionSet.for_seat === null || actionSet.for_seat === p.seat)
          .map((p) => ({ seat: p.seat, who: seatName(p) }));
  for (const seat of Object.keys(actionSet.picks)) {
    if (!rows.some((r) => r.seat === seat)) rows.push({ seat, who: seat });
  }
  return rows;
}

export function ButtonsUp(props: ButtonsUpProps): JSX.Element {
  const { api, sessionId, actionSet, players, viewMode, onChanged } = props;
  const [outcome, setOutcome] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (actionSet === null) {
    return (
      <section data-testid="picks-panel">
        <p data-testid="no-action-set" style={{ color: "#777" }}>
          No buttons on screen.
        </p>
      </section>
    );
  }
  const current = actionSet;
  const target = players.find((p) => p.seat === current.for_seat);

  async function resolve(body: { outcome?: string; choice_index?: number }): Promise<void> {
    setError(null);
    setBusy(true);
    try {
      await api.post<VersionResponse>(
        `/api/sessions/${sessionId}/action-sets/${current.id}/resolve`,
        body,
      );
      setOutcome("");
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "could not resolve");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section data-testid="picks-panel">
      <p data-testid="on-screen-prompt" style={{ margin: "0 0 4px" }}>
        On screen: <strong>{current.prompt === "" ? "(no question)" : current.prompt}</strong>{" "}
        <small data-testid="on-screen-for">
          for {target !== undefined ? seatName(target) : current.for_seat ?? "everyone"}
        </small>
      </p>
      <ol style={{ margin: "0 0 8px" }}>
        {current.choices.map((choice, index) => (
          <li key={index}>
            <span>{choice} {players.filter(p => current.picks[p.seat] === index)
              .map(p => p.name ?? p.label).join(", ")}{current.picks.party === index ? " Shared tablet" : ""}</span>{" "}
            <button
              type="button"
              data-testid={`use-choice-${index}`}
              onClick={() => void resolve({ choice_index: index })}
              disabled={busy}
            >
              This happens
            </button>
          </li>
        ))}
      </ol>
      <ul data-testid="pick-list" style={{ listStyle: "none", padding: 0, margin: "0 0 8px" }}>
        {pickRows(current, players, viewMode).map(({ seat, who }) => {
          const index = current.picks[seat];
          const picked = index !== undefined ? current.choices[index] : undefined;
          return (
            <li key={seat} data-testid={`pick-${seat}`}>
              {who}:{" "}
              {picked !== undefined ? <strong>{picked}</strong> : <em>no pick yet</em>}
            </li>
          );
        })}
      </ul>
      <button disabled={busy} onClick={() => void resolve({})}>Take the buttons down</button>
      <form onSubmit={(e) => { e.preventDefault(); void resolve({ outcome }); }}>
        <label htmlFor="action-outcome">What happens</label>{" "}
        <input
          id="action-outcome"
          data-testid="outcome-input"
          value={outcome}
          maxLength={PLAY_LIMITS.outcome}
          onChange={(e) => setOutcome(e.target.value)}
          style={{ width: "60%" }}
        />{" "}
        <button
          type="submit"
          data-testid="resolve-action-set"
          disabled={busy || outcome.trim() === ""}
        >
          Resolve
        </button>
      </form>
      {error !== null && (
        <p role="alert" data-testid="resolve-error" style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
    </section>
  );
}
