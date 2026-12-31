// Pictures on the Play page: the "Picture now" button, how many pictures are being made, each
// picture waiting for approval (Approve puts a scene picture on the children's screens, Reject
// deletes it), and the picture the children see now.
// POST /api/sessions/{sid}/images/request, .../images/{id}/approve and .../images/{id}/reject.
// Every picture is fetched through the shared request wrapper and shown from an object URL that
// is released when it is no longer shown (useObjectUrl).

import { useEffect, useState } from "react";
import type { JSX } from "react";

import { ApiError, sessionImagePath } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { ImageRequestResponse, PendingImage, PictureJob, VersionResponse } from "../../shared/types";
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

export function Elapsed({ since }: { since: string }): JSX.Element {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.floor((now - Date.parse(since)) / 1000));
  return <time dateTime={since}>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</time>;
}

function PendingCard(props: PendingCardProps): JSX.Element {
  const { api, campaignId, sessionId, picture, onChanged } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = picture.image_id;

  async function decide(action: "approve" | "reject" | "keep"): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const base = `/api/sessions/${sessionId}`;
      if (action === "reject" && picture.purpose === "avatar") {
        await api.request(`${base}/players/${picture.seat}/avatar?redo=${id}`, { method: "POST" });
      } else {
        const path = action === "keep" ? "approve" : action;
        await api.post<VersionResponse>(`${base}/images/${id}/${path}`, action === "keep" ? { keep_for_later: true } : {});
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
      className="tray-item pending-row"
    >
      <Picture
        api={api}
        path={sessionImagePath(campaignId, sessionId, id)}
        alt="A picture waiting for approval"
        testId={`pending-picture-${id}`}
      />
      <div><small>New picture{picture.origin === "timer" && " (made by the timer)"}</small>
      <strong>{picture.purpose === "avatar" ? "Avatar: " : ""}{picture.title}</strong>
      {picture.requested_at && <small className="request-age"><Elapsed since={picture.requested_at} /></small>}
      <div className="acts">
        <button
          type="button"
          data-testid={`approve-${id}`}
          disabled={busy}
          onClick={() => void decide("approve")}
        >
          {picture.purpose === "avatar" ? "Keep avatar" : "Show the children"}
        </button>
        {picture.purpose === "scene" && <button type="button" disabled={busy} onClick={() => void decide("keep")}>Keep for later</button>}
        <button
          type="button"
          data-testid={`reject-${id}`}
          disabled={busy}
          onClick={() => void decide("reject")}
        >
          {picture.purpose === "avatar" ? "Redo avatar" : "Throw away"}
        </button>
      </div></div>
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
  empty: boolean;
  jobs: PictureJob[];

  onChanged: () => void;
}

export function PendingPictures(props: PendingPicturesProps): JSX.Element {
  const { api, campaignId, sessionId, pending, openJobs, onChanged } = props;
  return (
    <div data-testid="pending-pictures">
      {props.jobs.map(job => (
        <div className="tray-item making-row" key={job.job_id} data-testid={`making-${job.job_id}`}>
          <small>Picture being made</small><strong>{job.purpose === "avatar" ? "avatar: " : ""}{job.title}</strong> <span><Elapsed since={job.requested_at} /> so far · usually about a minute{job.origin === "timer" && " · made by the timer"}</span>
        </div>
      ))}
      {openJobs > props.jobs.length && (
        <span data-testid="pictures-in-progress">
          Making {openJobs} {openJobs === 1 ? "picture" : "pictures"}...
        </span>
      )}
      {props.empty ? (
        <p data-testid="no-pending-pictures" style={{ color: "#777" }}>
          Nothing is waiting. Ideas and new pictures line up here for you to review.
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
    </div>
  );
}

export function NewPicture({ api, sessionId, onChanged, offerScene = false }: Pick<PendingPicturesProps, "api" | "sessionId" | "onChanged"> & { offerScene?: boolean }): JSX.Element {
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

  return <>
      {offerScene && <button disabled={busy} onClick={() => void pictureNow()}>Make a picture of this</button>}
      <button
        type="button"
        data-testid="picture-now"
        disabled={busy}
        onClick={() => void pictureNow()}
      >
        + New picture
      </button>{" "}
      {error !== null && (
        <p role="alert" data-testid="picture-request-error" style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
  </>;
}
