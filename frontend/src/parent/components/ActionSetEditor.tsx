// The action set editor of the Play page: a prompt, 2 to 4 choices and who the buttons are for
// (everyone, or one seat). POST /api/sessions/{sid}/action-sets {prompt, choices, for_seat?}.
// Showing a new set replaces the buttons on screen.

import { useEffect, useState } from "react";
import type { FormEvent, JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { PLAY_LIMITS } from "../../shared/types";
import type { Player } from "../../shared/types";

export interface ActionSetEditorProps {
  api: ApiClient;
  sessionId: string;
  players: Player[];
  currentSeat?: string;
  // Whether buttons are on screen now (a new set replaces them).
  replacing: boolean;
  onChanged: () => void;
}

const EMPTY_CHOICES: readonly string[] = Array.from({ length: PLAY_LIMITS.max_choices }, () => "");

export function seatName(player: Player): string {
  return player.name !== null ? `${player.label} (${player.name})` : player.label;
}

export function ActionSetEditor(props: ActionSetEditorProps): JSX.Element {
  const { api, sessionId, players, replacing, onChanged } = props;
  const [prompt, setPrompt] = useState("");
  const [choices, setChoices] = useState<string[]>([...EMPTY_CHOICES]);
  const [seatOverride, setSeatOverride] = useState<string | null>(null);
  const forSeat = seatOverride ?? props.currentSeat ?? "";
  const [quick, setQuick] = useState(false);
  useEffect(() => { setSeatOverride(null); }, [props.currentSeat]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const filled = choices.filter((c) => c.trim() !== "");
  const ready = filled.length >= PLAY_LIMITS.min_choices;

  function setChoice(index: number, value: string): void {
    setChoices((current) => current.map((c, i) => (i === index ? value : c)));
  }

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const body: { prompt: string; choices: string[]; for_seat?: string; quick?: boolean } = {
        prompt,
        choices: filled,
      };
      if (quick) body.quick = true;
      if (forSeat !== "") body.for_seat = forSeat;
      await api.post<{ id: string; version: number }>(
        `/api/sessions/${sessionId}/action-sets`,
        body,
      );
      setPrompt("");
      setChoices([...EMPTY_CHOICES]);
      setSeatOverride(null);
      setQuick(false);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "could not show");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      data-testid="action-set-editor"
      style={{ border: "1px solid #ccc", borderRadius: 8, padding: 12, marginBottom: 12 }}
    >
      <h2 style={{ fontSize: 20, marginTop: 0 }}>Action buttons</h2>
      <form onSubmit={(e) => void submit(e)}>
        <div style={{ marginBottom: 8 }}>
          <label htmlFor="action-prompt">Question</label>{" "}
          <input
            id="action-prompt"
            data-testid="action-prompt-input"
            placeholder="What do you do?"
            value={prompt}
            maxLength={PLAY_LIMITS.prompt}
            onChange={(e) => setPrompt(e.target.value)}
            style={{ width: "70%" }}
          />
        </div>
        {choices.map((choice, index) => (
          <div key={index} style={{ marginBottom: 6 }}>
            <label htmlFor={`action-choice-${index}`}>Choice {index + 1}</label>{" "}
            <input
              id={`action-choice-${index}`}
              data-testid={`action-choice-${index}`}
              placeholder={index < PLAY_LIMITS.min_choices ? "needed" : "optional"}
              value={choice}
              maxLength={PLAY_LIMITS.choice}
              onChange={(e) => setChoice(index, e.target.value)}
            />
          </div>
        ))}
        <div style={{ margin: "8px 0" }}>
          <label htmlFor="action-for-seat">For</label>{" "}
          <select
            id="action-for-seat"
            data-testid="action-for-seat"
            value={forSeat}
            onChange={(e) => setSeatOverride(e.target.value)}
          >
            <option value="">Everyone</option>
            {players.map((player) => (
              <option key={player.seat} value={player.seat}>
                {seatName(player)} only
              </option>
            ))}
          </select>
        </div>
        <label><input type="checkbox" checked={quick}
          onChange={(e) => setQuick(e.target.checked)} /> Quick action</label>{" "}
        <button type="submit" data-testid="show-action-set" disabled={busy || !ready}>
          {replacing ? "Show (replaces the buttons on screen)" : "Show buttons"}
        </button>
        {!ready && <span> Fill in at least {PLAY_LIMITS.min_choices} choices.</span>}
      </form>
      {error !== null && (
        <p role="alert" data-testid="action-set-error" style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
    </section>
  );
}
