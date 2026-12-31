// The child screen's main picture: the scene picture the parent approved (the child view's
// main_image_url). It is fetched through the shared request wrapper with the child token and shown
// from an object URL, released when the picture changes or the screen goes away. Until it has
// loaded, or if the server refuses it, the scene title remains visible.

import type { JSX } from "react";

import type { ApiClient } from "../../shared/api";
import { useObjectUrl } from "../../shared/useObjectUrl";

export interface MainPictureProps {
  api: ApiClient;
  // The gated picture path from the child view (main_image_url).
  path: string;
  sceneTitle: string;
}

export function MainPicture(props: MainPictureProps): JSX.Element {
  const { api, path, sceneTitle } = props;
  const { url } = useObjectUrl(api, path);
  return (
    <div style={{ textAlign: "center" }}>
      {sceneTitle && (
        <h2 data-testid="scene-title" style={{ fontSize: 48, margin: 16 }}>{sceneTitle}</h2>
      )}
      {url && (
        <img
          data-testid="main-picture"
          src={url}
          alt={sceneTitle || "The scene"}
          style={{ maxWidth: "100%", maxHeight: "60vh", objectFit: "contain", borderRadius: 12 }}
        />
      )}
    </div>
  );
}
