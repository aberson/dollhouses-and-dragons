// Pictures on the Play page: the "Picture now" button, how many pictures are being made, each
// picture waiting for approval (Approve puts a scene picture on the children's screens, Reject
// deletes it), and the picture the children see now.
// POST /api/sessions/{sid}/images/request, .../images/{id}/approve and .../images/{id}/reject.
// Every picture is fetched through the shared request wrapper and shown from an object URL that
// is released when it is no longer shown (useObjectUrl).

import { useState } from "react";
import type { JSX } from "react";

import { ApiError, sessionImagePath } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { ImageRequestResponse, PendingImage, VersionResponse } from "../../shared/types";
import { useObjectUrl } from "../../shared/useObjectUrl";

const REQUEST_ERRORS: Record<string, string> = {
  image_queue_full: "Several pictures are already being made. Wait for one to arrive.",
  session_not_playing: "Pictures can be made once the game has started.",
};

const DECISION_ERRORS: Record<string, string> = {
  image_not_pending: "That picture was already decided.",
};

function message(err: unknown, table: Record<string, string>, fallback: string): string {
  if (err instanceof ApiError) return table[err.code] ?? err.message;
  return err instanceof Error ? err.message : fallback;
}

interface PictureProps {
  api: ApiClient;
  path: string;
  alt: string;
  testId: string;
}

export function Picture(props: PictureProps): JSX.Element {
  const { url, error } = useObjectUrl(props.api, props.path);
  if (url === null) {
    return (
      <div data-testid={`${props.testId}-loading`} style={{ padding: 24, color: "#777" }}>
        {error === null ? "Loading the picture..." : "The picture could not be loaded."}
      </div>
    );
  }
  return (
    <img
      data-testid={props.testId}
      src={url}
      alt={props.alt}
      style={{ maxWidth: "100%", maxHeight: 260, borderRadius: 6 }}
    />
  );
}

interface PendingCardProps {
  api: ApiClient;
  campaignId: string;
  sessionId: string;
  picture: PendingImage;
  onChanged: () => void;
}

function PendingCard(props: PendingCardProps): JSX.Element {
  const { api, campaignId, sessionId, picture, onChanged } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = picture.image_id;

  async function decide(action: "approve" | "reject"): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const base = `/api/sessions/${sessionId}`;
      if (action === "reject" && picture.purpose === "avatar") {
        await api.request(`${base}/players/${picture.seat}/avatar?redo=${id}`, { method: "POST" });
      } else {
        await api.post<VersionResponse>(`${base}/images/${id}/${action}`, {});
      }
      onChanged();
    } catch (err) {
      setError(message(err, DECISION_ERRORS, `could not ${action} the picture`));
      setBusy(false);
      if (err instanceof ApiError && err.code === "image_not_pending") onChanged();
    }
  }

  return (
    <li
      data-testid={`pending-${id}`}
      style={{ border: "1px solid #ccc", borderRadius: 8, padding: 8, marginBottom: 8 }}
    >
      <Picture
        api={api}
        path={sessionImagePath(campaignId, sessionId, id)}
        alt="A picture waiting for approval"
        testId={`pending-picture-${id}`}
      />
      <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
        <button
          type="button"
          data-testid={`approve-${id}`}
          disabled={busy}
          onClick={() => void decide("approve")}
        >
          Approve (show the children)
        </button>
        <button
          type="button"
          data-testid={`reject-${id}`}
          disabled={busy}
          onClick={() => void decide("reject")}
        >
          {picture.purpose === "avatar" ? "Redo avatar" : "Reject (delete)"}
        </button>
      </div>
      {error !== null && (
        <p role="alert" data-testid={`decision-error-${id}`} style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
    </li>
  );
}

export interface PendingPicturesProps {
  api: ApiClient;
  campaignId: string;
  sessionId: string;
  pending: PendingImage[];
  openJobs: number;
  mainImageId: string | null;
  onChanged: () => void;
}

export function PendingPictures(props: PendingPicturesProps): JSX.Element {
  const { api, campaignId, sessionId, pending, openJobs, mainImageId, onChanged } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function pictureNow(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await api.post<ImageRequestResponse>(`/api/sessions/${sessionId}/images/request`, {});
      onChanged();
    } catch (err) {
      setError(message(err, REQUEST_ERRORS, "could not ask for a picture"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      data-testid="pending-pictures"
      style={{ border: "1px solid #ccc", borderRadius: 8, padding: 12, marginBottom: 12 }}
    >
      <h2 style={{ fontSize: 20, marginTop: 0 }}>Pictures</h2>
      <button
        type="button"
        data-testid="picture-now"
        disabled={busy}
        onClick={() => void pictureNow()}
      >
        Picture now
      </button>{" "}
      {openJobs > 0 && (
        <span data-testid="pictures-in-progress">
          Making {openJobs} {openJobs === 1 ? "picture" : "pictures"}...
        </span>
      )}
      {error !== null && (
        <p role="alert" data-testid="picture-request-error" style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
      {pending.length === 0 ? (
        <p data-testid="no-pending-pictures" style={{ color: "#777" }}>
          No pictures waiting for approval.
        </p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0, marginTop: 8 }}>
          {pending.map((p) => (
            <PendingCard
              key={p.image_id}
              api={api}
              campaignId={campaignId}
              sessionId={sessionId}
              picture={p}
              onChanged={onChanged}
            />
          ))}
        </ul>
      )}
      {mainImageId !== null && (
        <div data-testid="main-picture-panel">
          <h3 style={{ fontSize: 16 }}>On the children's screens now</h3>
          <Picture
            api={api}
            path={sessionImagePath(campaignId, sessionId, mainImageId)}
            alt="The picture the children see"
            testId="parent-main-picture"
          />
        </div>
      )}
    </section>
  );
}
