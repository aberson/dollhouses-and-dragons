import { useEffect, useState } from "react";
import type { JSX } from "react";
import type { ApiClient } from "../../shared/api";
import type { ShelfPicture } from "../../shared/types";
import { Picture } from "./PendingPictures";

interface Props {
  api: ApiClient;
  campaignId: string;
  sessionId: string;
  sceneTitle: string;
  mainImageId: string | null;
  matchingId?: string;
  version: number;
  onChanged: () => void;
  onPictures?: (items: ShelfPicture[]) => void;
}

export function ShelfStrip({ api, campaignId, sessionId, sceneTitle, mainImageId, matchingId, version, onChanged, onPictures }: Props): JSX.Element {
  const [pictures, setPictures] = useState<ShelfPicture[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api.get<ShelfPicture[]>(`/api/campaigns/${campaignId}/shelf`, { signal: controller.signal })
      .then((items) => {
        if (!controller.signal.aborted) { setPictures(items); onPictures?.(items); setError(""); }
      })
      .catch((err: Error) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [api, campaignId, version, onPictures]);

  async function show(id: string): Promise<void> {
    setBusy(true);
    try {
      await api.post(`/api/sessions/${sessionId}/shelf/${id}/show`, {});
      setError("");
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not show this picture");
    } finally {
      setBusy(false);
    }
  }

  const matches = (item: ShelfPicture) => item.title.trim().toLowerCase() === sceneTitle.trim().toLowerCase();
  const sorted = [...pictures].sort((a, b) => Number(matches(b)) - Number(matches(a)));
  return <>
    {matchingId && <button disabled={busy} onClick={() => void show(matchingId)}>Show the matching picture</button>}
    <section aria-label="Picture shelf" className="picture-strip">
    {error && <p role="status">{error}</p>}
    <ul>{sorted.map((item) => <li key={item.shelf_id}>
      <button disabled={busy} aria-label={`Show ${item.title}`} title={item.title}
        aria-pressed={mainImageId === item.shelf_id} onClick={() => void show(item.shelf_id)}>
        <Picture api={api} path={item.url} alt={item.title} testId={`shelf-${item.shelf_id}`} />
      </button>
    </li>)}</ul>
    </section>
  </>;
}
