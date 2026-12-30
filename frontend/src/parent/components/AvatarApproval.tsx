import { useRef, useState } from "react";
import type { JSX } from "react";

import { sessionImagePath } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { PendingImage, Player } from "../../shared/types";
import { Picture } from "./PendingPictures";

interface Props {
  api: ApiClient;
  campaignId: string;
  sessionId: string;
  player: Player;
  avatarOpen: boolean;
  pending: PendingImage[];
  onChanged: () => void;
}

export function AvatarApproval({ api, campaignId, sessionId, player, pending, avatarOpen, onChanged }: Props): JSX.Element {
  const referenceInput = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const base = `/api/sessions/${sessionId}`;

  async function decide(action: "make" | "approve" | "redo", imageId?: string): Promise<void> {
    setBusy(true);
    setError("");
    try {
      const route = `${base}/players/${player.seat}/avatar`;
      if (action === "approve") {
        await api.post(`${base}/images/${imageId}/approve`, {});
      } else if (action === "redo") {
        await api.request(`${route}?redo=${imageId}`, { method: "POST" });
      } else {
        const form = new FormData();
        const file = referenceInput.current?.files?.[0];
        if (file) form.append("reference", file);
        await api.request(route, { method: "POST", body: form });
        if (referenceInput.current) referenceInput.current.value = "";
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update the avatar");
    } finally {
      setBusy(false);
      onChanged();
    }
  }

  return (
    <fieldset disabled={busy}>
      <legend>Avatar for {player.name}</legend>
      {player.avatar_image_id && (
        <Picture api={api} path={sessionImagePath(campaignId, sessionId, player.avatar_image_id)}
          alt="Approved avatar" testId={`approved-${player.seat}`} />
      )}
      {pending.length === 0 && (
        <label>Reference picture (optional, up to 15 MB)
          <input ref={referenceInput} type="file" accept="image/png,image/jpeg,image/webp" disabled={avatarOpen} />
        </label>
      )}
      {pending.length === 0 && <button type="button" disabled={avatarOpen} onClick={() => void decide("make")}>Make avatar</button>}
      {pending.map(({ image_id }) => (
        <div key={image_id}>
          <Picture api={api} path={sessionImagePath(campaignId, sessionId, image_id)}
            alt="Avatar waiting for approval" testId={`pending-${image_id}`} />
          <button type="button" onClick={() => void decide("approve", image_id)}>Approve avatar</button>
          <button type="button" onClick={() => void decide("redo", image_id)}>Redo avatar</button>
        </div>
      ))}
      {error && <p role="alert">{error}</p>}
    </fieldset>
  );
}
