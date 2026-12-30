import { useState } from "react";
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
  pending: PendingImage[];
  onChanged: () => void;
}

export function AvatarApproval({ api, campaignId, sessionId, player, pending, onChanged }: Props): JSX.Element {
  const [reference, setReference] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const base = `/api/sessions/${sessionId}`;

  async function decide(action: "make" | "approve" | "redo", imageId?: string): Promise<void> {
    setBusy(true);
    setError("");
    try {
      if (imageId) {
        await api.post(`${base}/images/${imageId}/${action === "redo" ? "reject" : "approve"}`, {});
      }
      if (action !== "approve") {
        const form = new FormData();
        if (reference) form.append("reference", reference);
        await api.request(`${base}/players/${player.seat}/avatar`, { method: "POST", body: form });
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
      <label>Reference picture (optional, up to 15 MB)
        <input type="file" accept="image/png,image/jpeg,image/webp"
          onChange={(event) => setReference(event.target.files?.[0] ?? null)} />
      </label>
      {pending.length === 0 && <button type="button" onClick={() => void decide("make")}>Make avatar</button>}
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
