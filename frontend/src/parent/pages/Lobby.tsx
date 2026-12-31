// Lobby page: add players (a label and, if known, a character name: typed or picked from the
// campaign's saved characters), show pairing codes and which seats are paired, then Start.
// POST /api/sessions/{sid}/players {label, character_name?} and POST /api/sessions/{sid}/start.
// Every change re-reads the parent view (onChanged); the session.state signal does the same for
// changes made elsewhere.

import { PregenerateBox } from "../components/PregenerateBox";
import { useState } from "react";
import type { FormEvent, JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { ParentView } from "../../shared/types";
import { PairingCodes, PARTY_SEAT } from "../components/PairingCodes";
import { CHARACTER_NAME_MAX, PlayerCard } from "../components/PlayerCard";
import { SteerBox } from "../components/SteerBox";

export const LABEL_MAX = 40;

export interface LobbyProps {
  api: ApiClient;
  view: ParentView;
  onChanged: () => void;
}

function message(err: unknown): string {
  return err instanceof ApiError || err instanceof Error ? err.message : "something went wrong";
}

export function Lobby(props: LobbyProps): JSX.Element {
  const { api, view, onChanged } = props;
  const { session, state, campaign } = view;
  const options = session.options;
  const [label, setLabel] = useState("");
  const [characterName, setCharacterName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const players = state.players;
  const seatsLeft = Math.max(0, options.players - players.length);
  const heldIds = new Set(players.map((p) => p.character_id).filter((id) => id !== null));
  const freeSaved = view.saved_characters.filter((c) => !heldIds.has(c.character_id));

  async function addPlayer(e: FormEvent): Promise<void> {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const body: { label: string; character_name?: string } = { label };
      if (characterName.trim() !== "") body.character_name = characterName;
      await api.post<{ seat: string; version: number }>(
        `/api/sessions/${session.id}/players`,
        body,
      );
      setLabel("");
      setCharacterName("");
      onChanged();
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }

  async function start(): Promise<void> {
    setError(null);
    setBusy(true);
    try {
      await api.post<{ version: number }>(`/api/sessions/${session.id}/start`, {});
      onChanged();
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }

  const seed = options.seed ?? null;
  const seedParts =
    seed === null
      ? []
      : [seed.setting, seed.terrain, seed.inhabitants, seed.difficulty, seed.creature].filter(
          (part): part is string => typeof part === "string" && part !== "",
        );

  return (
    <section data-testid="lobby-page" className="parent-page lobby-page">
      <h1 style={{ fontSize: 24 }}>
        {session.name} <small>{campaign.name}</small>
      </h1>
      {error !== null && (
        <p role="alert" data-testid="lobby-error" style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}

      <div className="lobby-columns">
        <div className="card-stack">
          <section className="play-card"><h2>Players and screens</h2>
            <p>Open the child page on {options.view_mode === "party" ? "the shared screen" : "each child's device"} and enter its pairing code.</p>
            {!players.length && <p>Add a player first.</p>}
          </section>
          <ul data-testid="player-list" className="player-list">
            {players.map((player) => (
              <PlayerCard
                key={player.seat}
                api={api}
                sessionId={session.id}
                player={player}
                campaignId={campaign.id}
                avatarOpen={view.open_avatar_seats?.includes(player.seat) ?? false}
                pending={state.pending_images.filter((image) => image.purpose === "avatar" && image.seat === player.seat)}
                suggestions={view.suggestions.filter((card) => card.kind === "character" && card.seat === player.seat)}
                offered={freeSaved}
                connected={view.devices[player.seat]?.connected ?? false}
                paired={view.paired_seats.includes(player.seat)}
                showPairing={options.view_mode === "per-child"}
                onChanged={onChanged}
              />
            ))}
          </ul>

          {seatsLeft > 0 ? (
            <form className="play-card card-stack" data-testid="add-player-form" onSubmit={(e) => void addPlayer(e)}>
              <h2>Add a player ({seatsLeft} left)</h2>
              <label htmlFor="player-label">Child (as shown here, e.g. Child A)</label>{" "}
              <input
                id="player-label"
                data-testid="player-label-input"
                value={label}
                maxLength={LABEL_MAX}
                onChange={(e) => setLabel(e.target.value)}
              />{" "}
              <label htmlFor="player-character">Character name (optional)</label>{" "}
              <input
                id="player-character"
                data-testid="player-character-input"
                list="lobby-saved-characters"
                value={characterName}
                maxLength={CHARACTER_NAME_MAX}
                onChange={(e) => setCharacterName(e.target.value)}
              />
              <datalist id="lobby-saved-characters">
                {freeSaved.map((c) => (
                  <option key={c.character_id} value={c.name} />
                ))}
              </datalist>{" "}
              <button type="submit" data-testid="add-player" disabled={busy || label.trim() === ""}>
                Add player
              </button>
            </form>
          ) : (
            <p>Every seat is taken.</p>
          )}

          {options.view_mode === "party" && <section className="play-card"><h2>Shared screen</h2>
            <PairingCodes api={api} seat={PARTY_SEAT} connected={view.devices.party?.connected ?? false}
              paired={view.paired_seats.includes(PARTY_SEAT)} />
          </section>}
        </div>
        <aside className="card-stack">
          <PregenerateBox api={api} campaignId={campaign.id} sessionId={session.id} pending={state.pending_images} onChanged={onChanged} />
          <section className="play-card"><h2>Tell the helper</h2>
            <SteerBox api={api} sessionId={session.id} latestIdea={view.suggestions[view.suggestions.length - 1]?.id} />
          </section>
        </aside>
      </div>
      <footer className="lobby-footer">
        <div>
          <p data-testid="lobby-summary">
            {options.players} {options.players === 1 ? "player" : "players"},{" "}
            {options.view_mode === "party" ? "one shared screen" : "one device per child"}, microphone{" "}
            {options.whisper ? "on" : "off"}
            {seedParts.length > 0 && `. Adventure: ${seedParts.join(", ")}`}
          </p>
          {players.length === 0 && <small>Add at least one player to start.</small>}
        </div>
        <button
          type="button"
          data-testid="start-session"
          onClick={() => void start()}
          disabled={busy || players.length === 0}
          className="primary"
        >
          Start
        </button>
      </footer>
    </section>
  );
}
