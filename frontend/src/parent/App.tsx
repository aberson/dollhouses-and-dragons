// Parent control page. With no PIN set it shows PIN setup; otherwise PIN login. Signed in, it
// shows the page for the open session's state: Setup (no session open), Lobby (status lobby) or
// Play (status playing). The state is read from GET /api/sessions/current, so a reload lands on
// the same page.
// The parent token is kept for the browser session only (sessionStorage) and sent on every API
// call by the shared request wrapper. The WebSocket client (all topics) re-reads the view on each
// session.state signal and whenever its socket is accepted (first connect and every reconnect);
// when the server refuses the token (close 1008) it clears the token and the page goes back to
// PIN login. A refresh that fails keeps the current page and shows the error above it. An
// images.pending message re-reads the view too; notices messages are listed above the page.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { JSX } from "react";

import { ApiClient, ApiError, isAbortError } from "../shared/api";
import type { ParentView } from "../shared/types";
import type { WsClientOptions } from "../shared/wsClient";
import { addNotice, Notices, parseNotice } from "./components/Notices";
import type { NoticeItem } from "./components/Notices";
import { PinLogin } from "./components/PinLogin";
import { PinSetup } from "./components/PinSetup";
import { useTranscript } from "./play/HeardTab";
import "./parent.css";
import { TopBar } from "./shell/TopBar";
import { Ended } from "./pages/Ended";
import { Lobby } from "./pages/Lobby";
import { Play } from "./pages/Play";
import { Setup } from "./pages/Setup";
import { ParentWsClient } from "./ws";

export type Screen = "loading" | "setup" | "login" | "signed-in" | "error";

// Which screen to show. A stored token is only trusted once the server says a PIN exists (a
// token from before a PIN reset is useless); a token the server refuses is cleared by the
// request wrapper, which then sends the parent back to login.
export function chooseScreen(token: string | null, pinSet: boolean | null): Screen {
  if (pinSet === null) return "loading";
  if (!pinSet) return "setup";
  return token !== null ? "signed-in" : "login";
}

export interface ParentAppProps {
  api?: ApiClient;
  // Tests may pass their own WebSocket client; by default a ParentWsClient.
  makeWs?: (options: WsClientOptions) => { start(): void; stop(): void };
}

export type SessionPage = "loading" | "setup" | "lobby" | "play" | "error";

// Which page the open session's state calls for (null view: no session is open).
export function pageFor(view: ParentView | null | undefined): SessionPage {
  if (view === undefined) return "loading";
  if (view === null) return "setup";
  return view.state.status === "lobby" ? "lobby" : "play";
}

interface SessionPagesProps {
  signOut: () => void;
  api: ApiClient;
  makeWs: (options: WsClientOptions) => { start(): void; stop(): void };
  onAuthRefused: () => void;
}

function SessionPages(props: SessionPagesProps): JSX.Element {
  const { api, makeWs, onAuthRefused } = props;
  // undefined: loading; null: no session is open.
  const [view, setView] = useState<ParentView | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [ended, setEnded] = useState<{ campaignId: string; name: string } | null>(null);
  const [ending, setEnding] = useState(false);
  const [endError, setEndError] = useState("");
  const [reloads, setReloads] = useState(0);
  const reload = useCallback(() => setReloads((n) => n + 1), []);
  const [notices, setNotices] = useState<NoticeItem[]>([]);
  const [transcriptRevision, setTranscriptRevision] = useState(0);
  const refreshTranscript = () => setTranscriptRevision(n => n + 1);
  const nextNoticeId = useRef(1);
  const dismissNotice = useCallback(
    (id: number) => setNotices((list) => list.filter((n) => n.id !== id)),
    [],
  );

  useEffect(() => {
    const aborter = new AbortController();
    api
      .get<ParentView>("/api/sessions/current", { signal: aborter.signal })
      .then((current) => {
        setError(null);
        setView(current);
        setEnded(null);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        if (err instanceof ApiError && err.code === "no_open_session") {
          setError(null);
          setView(null);
          return;
        }
        setError(err instanceof Error ? err.message : "could not load the session");
      });
    return () => aborter.abort();
  }, [api, reloads]);

  useEffect(() => {
    const client = makeWs({
      getToken: () => api.tokens.get(),
      onEnvelope: (envelope) => {
        if (
          envelope.topic === "session.state" ||
          envelope.topic === "images.pending" ||
          envelope.topic === "suggestions"
        ) reload();
        if (envelope.topic === "transcript" || envelope.topic === "notices") refreshTranscript();
        if (envelope.topic === "notices") {
          const notice = parseNotice(envelope.payload);
          if (notice !== null) {
            const id = nextNoticeId.current++;
            setNotices((list) => addNotice(list, { ...notice, id }));
          }
        }
      },
      onReady: () => { reload(); refreshTranscript(); },
      clearToken: () => api.tokens.clear(),
      onAuthRefused,
    });
    client.start();
    return () => client.stop();
  }, [api, makeWs, onAuthRefused, reload]);

  // A failed refresh keeps the page that is showing (and anything typed into it) and says so
  // above it; the next signal or change tries again. Only a first load that fails has no page.
  const page: SessionPage = view === undefined && error !== null ? "error" : pageFor(view);
  const heard = useTranscript(api, page === "play" && view?.session.options.whisper ? view.session.id : undefined, reloads + transcriptRevision);
  const sessionKey = view ? view.campaign.id + "/" + view.session.id : "setup";
  useEffect(() => { setNotices([]); }, [sessionKey]);
  const banner = (
    <>
      {page !== "play" && <TopBar key={sessionKey} api={api} sessionOpen={!!view}
        transcriptSessionId={view?.session.options.whisper ? view.session.id : undefined}
        revision={reloads + transcriptRevision} />}
      {page !== "play" && <Notices notices={notices} onDismiss={dismissNotice} />}
      {error !== null && page !== "error" ? (
        <p role="alert" data-testid="session-refresh-error" style={{ color: "#c0392b" }}>
          Could not refresh the session: {error}. Showing the last view.
        </p>
      ) : null}
    </>
  );
  async function endSession(): Promise<void> {
    if (!view || ending) return;
    setEnding(true);
    setEndError("");
    try {
      await api.post(`/api/sessions/${view.session.id}/end?campaign_id=${view.campaign.id}`, {});
      setEnded({ campaignId: view.campaign.id, name: view.session.name });
      setView(null);
      reload();
    } catch (err) {
      setEndError(err instanceof Error ? err.message : "Could not end the session.");
    } finally {
      setEnding(false);
    }
  }

  if (ended && !view) {
    return <Ended api={api} campaignId={ended.campaignId} name={ended.name}
      onContinue={() => setEnded(null)} />;
  }

  switch (page) {
    case "loading":
      return <p>Loading the session...</p>;
    case "error":
      return (
        <p role="alert" data-testid="session-error">
          Could not load the session: {error}
        </p>
      );
    case "setup":
      return (
        <>
          {banner}
          <Setup api={api} onSessionCreated={reload} />
        </>
      );
    case "lobby":
      return (
        <>
          {banner}
          <Lobby key={sessionKey} api={api} view={view!} onChanged={reload} />
        </>
      );
    case "play":
      return (
        <>
          {banner}
          <TopBar key={sessionKey + "-bar"} api={api} sessionOpen signOut={props.signOut} view={view!}
            transcriptSessionId={view!.session.options.whisper ? view!.session.id : undefined}
            heard={heard} onDevicesChanged={reload} onMicChanged={refreshTranscript} revision={reloads + transcriptRevision} onEnd={() => void endSession()} ending={ending} endError={endError} />
          <Play key={sessionKey} api={api} view={view!} onChanged={reload}
            heard={heard} notices={<Notices notices={notices} onDismiss={dismissNotice} />} />
        </>
      );
  }
}

const defaultMakeWs = (options: WsClientOptions) => new ParentWsClient(options);

export default function ParentApp(props: ParentAppProps): JSX.Element {
  const [token, setToken] = useState<string | null>(null);
  const [pinSet, setPinSet] = useState<boolean | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const makeWs = props.makeWs ?? defaultMakeWs;

  const api = useMemo(
    () => props.api ?? new ApiClient({ onUnauthorized: () => setToken(null) }),
    [props.api],
  );

  useEffect(() => {
    setToken(api.tokens.get());
    const aborter = new AbortController();
    api
      .getAuthStatus({ signal: aborter.signal })
      .then((status) => setPinSet(status.pin_set))
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setLoadError(err instanceof Error ? err.message : "could not reach the server");
      });
    return () => aborter.abort();
  }, [api]);

  const screen: Screen = loadError !== null ? "error" : chooseScreen(token, pinSet);

  // The WebSocket refused the token (close 1008): it has cleared the stored token already.
  const authRefused = useCallback(() => setToken(null), []);

  const signedIn = useCallback(
    (newToken: string) => {
      api.tokens.set(newToken);
      setPinSet(true);
      setToken(newToken);
    },
    [api],
  );

  const signOut = useCallback(() => {
    api.tokens.clear();
    setToken(null);
  }, [api]);

  switch (screen) {
    case "loading":
      return (
        <main data-page="parent">
          <p>Loading...</p>
        </main>
      );
    case "error":
      return (
        <main data-page="parent">
          <h1>Dollhouses and Dragons</h1>
          <p role="alert">Could not reach the server: {loadError}</p>
        </main>
      );
    case "setup":
      return (
        <main data-page="parent">
          <PinSetup api={api} onSuccess={signedIn} onPinAlreadySet={() => setPinSet(true)} />
        </main>
      );
    case "login":
      return (
        <main data-page="parent">
          <PinLogin api={api} onSuccess={signedIn} onPinNotSet={() => setPinSet(false)} />
        </main>
      );
    case "signed-in":
      return (
        <main data-page="parent">
          <header style={{ display: "flex", justifyContent: "space-between", padding: 8 }}>
            <strong>Dollhouses and Dragons</strong>
            <span data-testid="signed-in">
              Signed in.{" "}
              <button type="button" onClick={signOut}>
                Sign out
              </button>
            </span>
          </header>
          <SessionPages signOut={signOut} api={api} makeWs={makeWs} onAuthRefused={authRefused} />
        </main>
      );
  }
}
