// Load a picture through the shared request wrapper and show it from an object URL.
//
// An <img src> cannot send the X-Dnd-Token header, so every picture is fetched as a blob with the
// token (ApiClient.getBlob) and shown from URL.createObjectURL. The object URL is released
// (URL.revokeObjectURL) as soon as the picture is no longer shown: when the path changes, when it
// becomes null, and when the component unmounts. A fetch still running for a path that is no
// longer wanted is aborted, and its late result is released at once, never shown.

import { useEffect, useState } from "react";

import { ApiError, isAbortError } from "./api";
import type { ApiClient } from "./api";

export interface ObjectUrlState {
  url: string | null;
  // The refusal code (for example "not_approved") or "error"; null while fine or loading.
  error: string | null;
}

export function useObjectUrl(api: ApiClient, path: string | null): ObjectUrlState {
  const [state, setState] = useState<ObjectUrlState>({ url: null, error: null });

  useEffect(() => {
    setState({ url: null, error: null });
    if (path === null) return undefined;
    const aborter = new AbortController();
    let objectUrl: string | null = null;
    let live = true;
    api
      .getBlob(path, { signal: aborter.signal })
      .then((blob) => {
        const made = URL.createObjectURL(blob);
        if (!live) {
          URL.revokeObjectURL(made);
          return;
        }
        objectUrl = made;
        setState({ url: made, error: null });
      })
      .catch((err: unknown) => {
        if (!live || isAbortError(err)) return;
        setState({ url: null, error: err instanceof ApiError ? err.code : "error" });
      });
    return () => {
      live = false;
      aborter.abort();
      if (objectUrl !== null) URL.revokeObjectURL(objectUrl);
    };
  }, [api, path]);

  return state;
}
