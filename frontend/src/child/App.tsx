// Child screen. Without a child token it shows the pairing screen; with one it shows the child
// view from GET /api/child/view: per-child, the seat header (avatar placeholder top left, name top
// middle) and an empty main area; on a shared party screen, every seat.
//
// The device holds only its child token (browser session storage, its own key) and its own view;
// it never calls a parent route or stores anything else. The view is re-read on each
// session.state signal and after a reconnect. Whenever the server refuses the token (HTTP 401, a
// seat that is no longer in the session, or WebSocket close 1008 when the session ends) the token
// is cleared and the device goes back to the pairing screen.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { JSX } from "react";

import {
  ApiClient,
  ApiError,
  CHILD_TOKEN_STORAGE_KEY,
  isAbortError,
  sessionTokenStore,
} from "../shared/api";
import type { ChildView } from "../shared/types";
import type { WsClientOptions } from "../shared/wsClient";
import { PairScreen } from "./components/PairScreen";
import { PartyHeader } from "./components/PartyHeader";
import { SeatHeader } from "./components/SeatHeader";
import { ChildWsClient } from "./ws";

// Refusals that mean "pair this device again" (401s are handled by the request wrapper).
const REPAIR_CODES = new Set(["child_seat_gone", "auth_scope_forbidden"]);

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
    const client = makeWs({
      getToken: () => api.tokens.get(),
      onEnvelope: (envelope) => {
        if (envelope.topic === "session.state") reload();
      },
      onReconnect: reload,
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
  return (
    <div data-testid="child-view" data-view-mode={view.view_mode} style={{ minHeight: "100vh" }}>
      {view.view_mode === "party" ? (
        <PartyHeader seats={view.party} />
      ) : (
        view.me !== null && <SeatHeader seat={view.me} />
      )}
      {error !== null && (
        <p role="status" style={{ fontSize: 22, textAlign: "center" }}>
          {error}
        </p>
      )}
      <div data-testid="child-main" style={{ minHeight: "60vh" }} />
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
