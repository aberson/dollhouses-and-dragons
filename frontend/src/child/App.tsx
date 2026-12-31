// Child screen. Without a child token it shows the pairing screen; with one it shows the child
// view from GET /api/child/view: per-child, the seat header (avatar placeholder top left, name top
// middle); on a shared party screen, every seat. The main area shows the approved main picture
// (fetched with the child token and shown from an object URL), or the scene title until there is
// one, and, over its lower middle, the action buttons: one tap picks
// (POST /api/child/pick), the "?" beside each reads it aloud. The screen is kept awake while
// paired (Screen Wake Lock, where the browser has it).
//
// The device holds only its child token (browser session storage, its own key) and its own view;
// it never calls a parent route or stores anything else. The view is re-read on each
// session.state signal, after each pick, and whenever its socket is accepted (first connect and
// every reconnect). Whenever the server refuses the token (HTTP 401, a seat that is no longer in
// the session, or WebSocket close 1008 when the session ends) the token is cleared and the device
// goes back to the pairing screen.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { JSX } from "react";

import {
  ApiClient,
  ApiError,
  CHILD_TOKEN_STORAGE_KEY,
  isAbortError,
  sessionTokenStore,
} from "../shared/api";
import type { ChildView, VersionResponse } from "../shared/types";
import type { WsClientOptions } from "../shared/wsClient";
import { ActionButtons } from "./components/ActionButtons";
import { TurnBanner } from "./components/TurnBanner";
import { MainPicture } from "./components/MainPicture";
import { PairScreen } from "./components/PairScreen";
import { PartyHeader } from "./components/PartyHeader";
import { SeatHeader } from "./components/SeatHeader";
import { holdScreenWakeLock } from "./wakeLock";
import { ChildWsClient } from "./ws";

// Refusals that mean "pair this device again" (401s are handled by the request wrapper).
const REPAIR_CODES = new Set(["child_seat_gone", "auth_scope_forbidden"]);
// A pick refused because the buttons changed meanwhile: re-read the view, no error to show.
const STALE_PICK_CODES = new Set(["action_set_not_current", "session_not_playing"]);

// Hold a screen wake lock while mounted; take it again when the page becomes visible.
function useScreenWakeLock(): void {
  useEffect(() => holdScreenWakeLock(), []);
}

export interface ChildAppProps {
  api?: ApiClient;
  makeWs?: (options: WsClientOptions) => { start(): void; stop(): void };
}

const defaultMakeWs = (options: WsClientOptions) => new ChildWsClient(options);

interface ChildScreenProps {
  api: ApiClient;
  makeWs: (options: WsClientOptions) => { start(): void; stop(): void };
  onUnpaired: () => void;
}

function ChildScreen(props: ChildScreenProps): JSX.Element {
  const { api, makeWs, onUnpaired } = props;
  const [view, setView] = useState<ChildView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloads, setReloads] = useState(0);
  const reload = useCallback(() => setReloads((n) => n + 1), []);
  useScreenWakeLock();

  const pick = useCallback(
    async (actionSetId: string, choiceIndex: number): Promise<void> => {
      try {
        await api.post<VersionResponse>("/api/child/pick", {
          action_set_id: actionSetId,
          choice_index: choiceIndex,
        });
      } catch (err) {
        if (err instanceof ApiError && STALE_PICK_CODES.has(err.code)) {
          reload();
          return;
        }
        if (err instanceof ApiError && REPAIR_CODES.has(err.code)) {
          api.tokens.clear();
          onUnpaired();
          return;
        }
        throw err;
      }
      reload();
    },
    [api, onUnpaired, reload],
  );

  useEffect(() => {
    const aborter = new AbortController();
    api
      .get<ChildView>("/api/child/view", { signal: aborter.signal })
      .then((next) => {
        setError(null);
        setView(next);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        if (err instanceof ApiError && REPAIR_CODES.has(err.code)) {
          api.tokens.clear();
          onUnpaired();
          return;
        }
        // 401: the request wrapper already cleared the token and called onUnpaired.
        if (err instanceof ApiError && err.status === 401) return;
        setError("Lost the game for a moment. Trying again...");
      });
    return () => aborter.abort();
  }, [api, onUnpaired, reloads]);

  useEffect(() => {
    const visible = () => {
      if (document.visibilityState === "visible") reload();
    };
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("online", reload);
    window.addEventListener("pageshow", reload);
    return () => {
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("online", reload);
      window.removeEventListener("pageshow", reload);
    };
  }, [reload]);

  useEffect(() => {
    const client = makeWs({
      getToken: () => api.tokens.get(),
      onEnvelope: (envelope) => {
        if (envelope.topic === "session.state") reload();
      },
      onReady: reload,
      clearToken: () => api.tokens.clear(),
      onAuthRefused: onUnpaired,
    });
    client.start();
    return () => client.stop();
  }, [api, makeWs, onUnpaired, reload]);

  if (view === null) {
    return (
      <p data-testid="child-loading" style={{ fontSize: 28, textAlign: "center" }}>
        {error ?? "Getting ready..."}
      </p>
    );
  }
  const actionSet = view.action_set;
  return (
    <div data-testid="child-view" data-view-mode={view.view_mode} style={{ minHeight: "100vh" }}>
      {view.view_mode === "party" ? (
        <PartyHeader api={api} seats={view.party} />
      ) : (
        view.me !== null && <SeatHeader api={api} seat={view.me} />
      )}
      {view.turn && <TurnBanner turn={view.turn} />}
      {error !== null && (
        <p role="status" style={{ fontSize: 22, textAlign: "center" }}>
          {error}
        </p>
      )}
      <div
        data-testid="child-main"
        style={{
          minHeight: "60vh",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
        }}
      >
        <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center" }}>
          {view.main_image_url !== null ? (
            <MainPicture api={api} path={view.main_image_url} sceneTitle={view.scene_title} />
          ) : (
            view.scene_title !== "" && (
              <h2
                data-testid="scene-title"
                style={{ fontSize: 48, textAlign: "center", margin: 16 }}
              >
                {view.scene_title}
              </h2>
            )
          )}
        </div>
        {actionSet !== null && (
          <ActionButtons
            key={actionSet.id}
            actionSet={actionSet}
            onPick={(index) => pick(actionSet.id, index)}
          />
        )}
      </div>
    </div>
  );
}

export default function ChildApp(props: ChildAppProps): JSX.Element {
  // null until the stored token has been looked at.
  const [paired, setPaired] = useState<boolean | null>(null);
  const unpair = useCallback(() => setPaired(false), []);
  const api = useMemo(
    () =>
      props.api ??
      new ApiClient({
        tokens: sessionTokenStore(undefined, CHILD_TOKEN_STORAGE_KEY),
        onUnauthorized: () => setPaired(false),
      }),
    [props.api],
  );
  const makeWs = props.makeWs ?? defaultMakeWs;

  useEffect(() => {
    setPaired(api.tokens.get() !== null);
  }, [api]);

  const onPaired = useCallback(
    (token: string) => {
      api.tokens.set(token);
      setPaired(true);
    },
    [api],
  );

  return (
    <main data-page="child" style={{ fontFamily: "sans-serif" }}>
      {paired === true && <ChildScreen api={api} makeWs={makeWs} onUnpaired={unpair} />}
      {paired === false && <PairScreen api={api} onPaired={onPaired} />}
    </main>
  );
}
