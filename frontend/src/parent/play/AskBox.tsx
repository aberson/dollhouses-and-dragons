// The action set editor of the Play page: a prompt, 2 to 4 choices and who the buttons are for
// (everyone, or one seat). POST /api/sessions/{sid}/action-sets {prompt, choices, for_seat?}.
// Showing a new set replaces the buttons on screen.

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { PLAY_LIMITS } from "../../shared/types";
import type { Player, Suggestion } from "../../shared/types";

export interface SeenButtons {
  seen_action_set_id: string | null;
  seen_picks: number;
}
export type ShowButtons = (seen: SeenButtons) => Promise<void>;
export type ConfirmShow = (show: ShowButtons) => void;

export interface AskBoxProps {
  api: ApiClient;
  sessionId: string;
  players: Player[];
  draft: Suggestion | null;
  suggested: { prompt: string; choices: string[] } | null;
  onDirty: (dirty: boolean) => void;
  clearDraft: () => void;
  currentSeat?: string;
  inEncounter: boolean;
  confirmShow: ConfirmShow;
  forSeat: string;
  selectSeat: (seat: string | null) => void;
  followsTurn: boolean;
  recent: { prompt: string; choices: string[] }[];
  // Whether buttons are on screen now (a new set replaces them).
  replacing: boolean;
  onChanged: () => void;
}

const EMPTY_CHOICES: readonly string[] = Array.from({ length: PLAY_LIMITS.max_choices }, () => "");

export function seatName(player: Player): string {
  return player.name !== null ? `${player.label} (${player.name})` : player.label;
}

export function AskBox(props: AskBoxProps): JSX.Element {
  const { api, sessionId, players, replacing, onChanged } = props;
  const [prompt, setPrompt] = useState("What do you do?");
  const [choices, setChoices] = useState<string[]>([...EMPTY_CHOICES]);
  const { forSeat, selectSeat } = props;
  const [quick, setQuick] = useState(false);
  useEffect(() => { setQuick(false); }, [props.inEncounter]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [held, setHeld] = useState<AskBoxProps["suggested"]>(null);
  const [hover, setHover] = useState(false);
  const [focus, setFocus] = useState(false);
  const [editingSet, setEditingSet] = useState(false);
  const [askingAnother, setAskingAnother] = useState(false);
  const frozen = hover || focus || editingSet;
  const suggested = props.suggested && (frozen && held ? held : props.suggested);
  const newer = !!suggested && JSON.stringify(suggested) !== JSON.stringify(props.suggested);
  useEffect(() => {
    if (!frozen || !props.suggested) setHeld(props.suggested);
  }, [frozen, props.suggested]);
  async function another(): Promise<void> {
    setAskingAnother(true);
    try {
      await api.post(`/api/sessions/${sessionId}/suggested-set/another`, {});
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not ask for another set.");
    } finally {
      setAskingAnother(false);
    }
  }

  const { draft, onDirty } = props;
  useEffect(() => {
    if (!draft) return;
    setPrompt(draft.title);
    setChoices(EMPTY_CHOICES.map((_, i) => draft.choices?.[i] ?? ""));
  }, [draft]);
  useEffect(() => {
    onDirty(prompt !== "What do you do?" || choices.some(c => c.trim() !== ""));
  }, [prompt, choices, onDirty]);

  const filled = choices.filter((c) => c.trim() !== "");
  const ready = filled.length >= PLAY_LIMITS.min_choices;

  function setChoice(index: number, value: string): void {
    setChoices((current) => current.map((c, i) => (i === index ? value : c)));
  }

  function ask(question: string, options: string[]): void {
    if (!question.trim()) {
      setError("Enter a question first.");
      return;
    }
    props.confirmShow(seen => submit(question.trim(), options, seen));
  }

  async function submit(question: string, options: string[], seen: SeenButtons): Promise<void> {
    setError(null);
    setBusy(true);
    try {
      const body: { prompt: string; choices: string[]; for_seat?: string; quick?: boolean } = {
        prompt: question,
        choices: options,
      };
      if (quick && props.inEncounter) body.quick = true;
      if (forSeat !== "") body.for_seat = forSeat;
      await api.post<{ id: string; version: number }>(
        `/api/sessions/${sessionId}/action-sets`,
        { ...body, ...seen },
      );
      setPrompt("What do you do?");
      setChoices([...EMPTY_CHOICES]);
      setEditingSet(false);
      props.clearDraft();
      selectSeat(null);
      setQuick(false);
      onChanged();
    } catch (err) {
      if (err instanceof ApiError && err.code === "picks_changed") throw err;
      setError(err instanceof Error ? err.message : "could not show");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      data-testid="action-set-editor"
      style={{ border: "1px solid #ccc", borderRadius: 8, padding: 12, marginBottom: 12 }}
    >
      <h2 style={{ fontSize: 20, marginTop: 0 }}>Ask the children</h2>
      {suggested && <section aria-label="Suggested question"
        onPointerEnter={() => { setHeld(suggested); setHover(true); }}
        onPointerLeave={() => setHover(false)}
        onFocus={() => { setHeld(suggested); setFocus(true); }}
        onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setFocus(false); }}>
        <strong>{suggested.prompt}</strong>
        <ul>{suggested.choices.map(choice => <li key={choice}>{choice}</li>)}</ul>
        {newer && <small>Newer suggestion ready</small>}
        <button disabled={busy} onClick={() => ask(suggested.prompt, suggested.choices)}>Show buttons</button>
        <button disabled={busy} onClick={() => {
          if (prompt !== "What do you do?" || choices.some(choice => choice.trim())) {
            setError("Finish or clear the question already typed first.");
            return;
          }
          setHeld(suggested);
          setEditingSet(true);
          setPrompt(suggested.prompt);
          setChoices(EMPTY_CHOICES.map((_, i) => suggested.choices[i] ?? ""));
        }}>Change first</button>
        <button disabled={askingAnother} onClick={() => void another()}>Another</button>
      </section>}
      {(draft || editingSet) && <p>Draft &mdash; not on the screens yet</p>}
      <button type="button" disabled={busy} onClick={() =>
        ask(prompt === "What do you do?" ? "Yes or no?" : prompt, ["Yes", "No"])}>Yes / No</button>
      {props.recent.map((item, i) =>
        <button key={i} type="button" disabled={busy} onClick={() => ask(item.prompt, item.choices)}>
          Again: {item.prompt}
        </button>)}
      <form onSubmit={(e) => { e.preventDefault(); ask(prompt, filled); }}>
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
            onChange={(e) => selectSeat(e.target.value)}
          >
            <option value="">Everyone</option>
            {players.map((player) => (
              <option key={player.seat} value={player.seat}>
                {seatName(player)} only
              </option>
            ))}
          </select>
          {props.currentSeat && props.followsTurn && <small> Follows the current turn</small>}
        </div>
        {props.inEncounter && <label><input type="checkbox" checked={quick}
          onChange={(e) => setQuick(e.target.checked)} /> Does not use the turn</label>}{" "}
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
