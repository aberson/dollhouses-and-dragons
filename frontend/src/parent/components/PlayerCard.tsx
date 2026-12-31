// One player in the lobby: the child's label, the character (type a name or pick a saved one) and
// whether a device is paired for the seat. POST /api/sessions/{sid}/players/{seat}/character.
// A name whose id is already saved in the campaign reuses that saved character (the server
// decides); a character another seat holds is refused and the message is shown.

import { useState } from "react";
import type { FormEvent, JSX } from "react";

import { initials } from "../../child/components/SeatHeader";
import { Picture } from "./PendingPictures";
import { PairingCodes } from "./PairingCodes";
import { ApiError, sessionImagePath } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { PendingImage, Player, SavedCharacter, Suggestion } from "../../shared/types";
import { AvatarApproval } from "./AvatarApproval";
import { SuggestionStrip } from "./SuggestionStrip";

export const CHARACTER_NAME_MAX = 60;

export interface PlayerCardProps {
  api: ApiClient;
  campaignId: string;
  avatarOpen: boolean;
  pending: PendingImage[];
  sessionId: string;
  player: Player;
  // Saved characters no other seat holds (offered as picks).
  offered: SavedCharacter[];
  suggestions: Suggestion[];
  paired: boolean;
  connected: boolean;
  // Per-child sessions show a pairing state per seat; a party session pairs one shared screen.
  showPairing: boolean;
  onChanged: () => void;
}

export function PlayerCard(props: PlayerCardProps): JSX.Element {
  const { api, sessionId, player, offered, paired, showPairing, onChanged } = props;
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const listId = `saved-characters-${player.seat}`;

  async function setCharacter(characterName: string): Promise<void> {
    setError(null);
    setBusy(true);
    try {
      await api.post<{ version: number }>(
        `/api/sessions/${sessionId}/players/${player.seat}/character`,
        { character_name: characterName },
      );
      setName("");
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "could not save");
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent): void {
    e.preventDefault();
    if (name.trim() !== "") void setCharacter(name);
  }

  return (
    <li
      data-testid={`player-card-${player.seat}`}
      className="play-card player-card"
    >
      <div className="player-identity">
        <div className="avatar-disc">
          {player.avatar_image_id ? <Picture api={api}
            path={sessionImagePath(props.campaignId, sessionId, player.avatar_image_id)}
            alt="Approved avatar" testId={`approved-${player.seat}`} /> : initials(player.name || player.label)}
        </div>
        <div><h3>{player.label}</h3>
          <span data-testid={`character-${player.seat}`}>{player.name ? `Plays ${player.name}` : "No character yet"}</span>
        </div>
      </div>
      {showPairing && <PairingCodes api={api} seat={player.seat} paired={paired} connected={props.connected} />}
      <SuggestionStrip api={api} sessionId={sessionId} suggestions={props.suggestions}
        onChanged={onChanged} />
      <form onSubmit={submit}>
        <label htmlFor={`character-input-${player.seat}`}>Character name</label>{" "}
        <input
          id={`character-input-${player.seat}`}
          data-testid={`character-input-${player.seat}`}
          list={listId}
          value={name}
          maxLength={CHARACTER_NAME_MAX}
          onChange={(e) => setName(e.target.value)}
          disabled={busy}
        />
        <datalist id={listId}>
          {offered.map((c) => (
            <option key={c.character_id} value={c.name} />
          ))}
        </datalist>{" "}
        <button type="submit" disabled={busy || name.trim() === ""}>
          Set
        </button>
      </form>
      {offered.length > 0 && (
        <div style={{ marginTop: 8 }}>
          Saved characters:{" "}
          {offered.map((c) => (
            <button
              key={c.character_id}
              type="button"
              data-testid={`pick-${player.seat}-${c.character_id}`}
              onClick={() => void setCharacter(c.name)}
              disabled={busy}
              style={{ marginRight: 6 }}
            >
              {c.name}
            </button>
          ))}
        </div>
      )}
      {player.name && (
        <AvatarApproval
          key={player.character_id}
          api={api}
          campaignId={props.campaignId}
          sessionId={sessionId}
          player={player}
          avatarOpen={props.avatarOpen}
          pending={props.pending}
          onChanged={onChanged}
        />
      )}
      {error !== null && (
        <p role="alert" data-testid={`player-error-${player.seat}`} style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
    </li>
  );
}
