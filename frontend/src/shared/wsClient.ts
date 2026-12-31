// The one WebSocket client both pages use (parent/ws.ts and child/ws.ts are thin wrappers that
// pick the topics). Adapted from the toybox project (MIT), same author.
//
// Owns one socket to /ws. On open it sends {type:"auth", token} as the first message, then
// {type:"subscribe", topics:[...]}; it surfaces envelopes and replies through callbacks and
// answers pings with pongs. The token is read fresh on every (re)connect via getToken, so a
// replaced token is never reused, and it is never placed in the URL (the backend ignores a token
// in the URL). With no token the client sends nothing, closes the socket and retries later.
//
// Reconnects back off 1s,2s,4s,8s,16s,30s,30s... +/-25% jitter. The backoff resets only when the
// server accepts the auth message (its "ready" reply), never on socket open: the server accepts
// the upgrade before it looks at the token, so an open socket proves nothing.
//
// onReady fires on every accepted auth, the first one included. A page fetches its view, then the
// socket becomes ready a moment later; a change that lands in between sends its session.state
// signal to nobody, so the page re-reads its view on ready as well as on each signal. After a
// reconnect the same call catches up on every signal missed while the socket was down.
//
// A policy close (1008) means the server refused the token or the session (unknown, revoked or
// expired token; a child's session has ended). Retrying cannot help, so the client stops
// reconnecting, calls clearToken, then onAuthRefused, so the page can send the parent back to PIN
// login or the child back to pairing. start() begins again once a new token exists.

import { wsUrl } from "./api";
import type { Topic } from "./types";

export type WsState = "idle" | "connecting" | "open" | "closed";

export interface Envelope {
  topic: string;
  ts: string;
  payload: Record<string, unknown>;
  schema_version: number;
}

// src/dnd/ws/server.py CLOSE_POLICY.
export const CLOSE_POLICY = 1008;

export const MAX_BACKOFF_MS = 30_000;
// The doubling schedule ends at the cap, which is written once (MAX_BACKOFF_MS).
export const BASE_BACKOFF_MS: readonly number[] = [1_000, 2_000, 4_000, 8_000, 16_000, MAX_BACKOFF_MS];
const JITTER_FRACTION = 0.25;

// Compute the next reconnect delay (ms) for the given attempt index (0 = first retry). The
// schedule doubles to a 30s cap, +/-25% jitter. The optional `random` lets tests pin it.
export function computeBackoffMs(attempt: number, random: () => number = Math.random): number {
  const idx = Math.max(0, Math.floor(attempt));
  const base = idx < BASE_BACKOFF_MS.length ? BASE_BACKOFF_MS[idx]! : MAX_BACKOFF_MS;
  // random() in [0,1); shift to [-1,1) then scale.
  const jitter = (random() * 2 - 1) * JITTER_FRACTION;
  const result = Math.round(base * (1 + jitter));
  // Floor at 1ms so callers never see a non-positive timeout.
  return Math.max(1, result);
}

// The socket URL must not carry a query string or fragment: the token travels only in the auth
// message, and nothing else belongs there.
export function assertCleanWsUrl(url: string): string {
  if (url.includes("?") || url.includes("#")) {
    throw new Error("the WebSocket URL takes no query string; the token goes in the auth message");
  }
  return url;
}

export interface WsClientOptions {
  url?: string; // defaults to ws://<this page's host>/ws
  // Called on every (re)connect to fetch a fresh token.
  getToken: () => string | null;
  topics?: readonly Topic[];
  onEnvelope: (envelope: Envelope) => void;
  onState?: (state: WsState) => void;
  onRejected?: (rejected: string[]) => void;
  onReady?: () => void; // fires on every accepted auth, the first included (re-read your view)
  // After a policy close (1008): reconnecting has stopped. clearToken runs first, then
  // onAuthRefused (parent: back to PIN login; child: back to pairing).
  clearToken?: () => void;
  onAuthRefused?: () => void;
  silenceMs?: number;
  // Override hooks for tests:
  socketFactory?: (url: string) => WebSocket;
  setTimeoutImpl?: typeof setTimeout;
  clearTimeoutImpl?: typeof clearTimeout;
  random?: () => number;
}

export class WsClient {
  private readonly opts: WsClientOptions & { url: string; topics: readonly Topic[] };

  private socket: WebSocket | null = null;
  private state: WsState = "idle";
  private silenceTimer?: ReturnType<typeof setTimeout>;
  private attempt = 0;
  private stopped = false;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(options: WsClientOptions, defaultTopics: readonly Topic[]) {
    this.opts = {
      ...options,
      url: assertCleanWsUrl(options.url ?? wsUrl()),
      topics: options.topics ?? defaultTopics,
    };
  }

  // Connect. A no-op while a socket is open or a reconnect is pending, so a repeated call (a
  // React effect run twice) never opens a second socket.
  start(): void {
    if (this.socket !== null || this.reconnectTimer !== null) return;
    this.stopped = false;
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    clearTimeout(this.silenceTimer);
    this.clearReconnect();
    this.dropSocket();
    this.setState("closed");
  }

  getState(): WsState {
    return this.state;
  }

  private clearReconnect(): void {
    if (this.reconnectTimer !== null) {
      const clear = this.opts.clearTimeoutImpl ?? clearTimeout;
      clear(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  private dropSocket(): void {
    if (this.socket === null) return;
    // Detach handlers before close so in-flight events on the doomed socket don't fire user
    // callbacks afterwards.
    const sock = this.socket;
    sock.onopen = null;
    sock.onmessage = null;
    sock.onclose = null;
    sock.onerror = null;
    try {
      sock.close();
    } catch {
      // ignore
    }
    this.socket = null;
  }

  private setState(next: WsState): void {
    if (this.state === next) return;
    this.state = next;
    this.opts.onState?.(next);
  }

  private connect(): void {
    this.setState("connecting");
    const factory = this.opts.socketFactory ?? ((url: string) => new WebSocket(url));
    let sock: WebSocket;
    try {
      sock = factory(this.opts.url);
    } catch {
      this.handleClose(undefined);
      return;
    }
    this.socket = sock;

    const watchSilence = () => {
      if (this.opts.silenceMs === undefined) return;
      clearTimeout(this.silenceTimer);
      this.silenceTimer = setTimeout(() => {
        this.dropSocket();
        this.handleClose(undefined);
      }, this.opts.silenceMs);
    };
    watchSilence();

    sock.onopen = () => {
      // Server contract: the first message is {"type":"auth", token}. Read a fresh token on
      // each open so a stale value is not reused.
      const token = this.opts.getToken();
      if (typeof token !== "string" || token.length === 0) {
        try {
          sock.close();
        } catch {
          // onclose drives the retry
        }
        return;
      }
      try {
        sock.send(JSON.stringify({ type: "auth", token }));
        sock.send(JSON.stringify({ type: "subscribe", topics: this.opts.topics }));
      } catch {
        // a send failure will surface as onclose
      }
    };

    sock.onmessage = (event: MessageEvent) => {
      watchSilence();
      this.handleMessage(sock, event);
    };

    sock.onerror = () => {
      // Let onclose drive reconnect.
    };

    sock.onclose = (event: CloseEvent) => {
      this.handleClose(event?.code);
    };
  }

  private handleMessage(sock: WebSocket, event: MessageEvent): void {
    const data: unknown = event.data;
    if (typeof data !== "string") return;
    let parsed: unknown;
    try {
      parsed = JSON.parse(data);
    } catch {
      return;
    }
    if (typeof parsed !== "object" || parsed === null) return;
    const rec = parsed as Record<string, unknown>;
    const kind = rec["type"];
    if (kind === "ready") {
      // The server accepted the token: only now is the connection good.
      this.attempt = 0;
      this.setState("open");
      this.opts.onReady?.();
      return;
    }
    if (kind === "subscribed" || kind === "error") {
      const rejected = rec["rejected"];
      if (Array.isArray(rejected) && rejected.length > 0) {
        const strings = rejected.filter((r): r is string => typeof r === "string");
        if (strings.length > 0) {
          this.opts.onRejected?.(strings);
        }
      }
      return;
    }
    if (kind === "ping") {
      try {
        sock.send(JSON.stringify({ type: "pong" }));
      } catch {
        // ignore
      }
      return;
    }
    if (typeof rec["topic"] === "string" && typeof rec["ts"] === "string") {
      const rawPayload = rec["payload"];
      const payload: Record<string, unknown> =
        typeof rawPayload === "object" && rawPayload !== null && !Array.isArray(rawPayload)
          ? (rawPayload as Record<string, unknown>)
          : {};
      this.opts.onEnvelope({
        topic: String(rec["topic"]),
        ts: String(rec["ts"]),
        payload,
        schema_version: Number(rec["schema_version"] ?? 1),
      });
    }
  }

  private handleClose(code: number | undefined): void {
    clearTimeout(this.silenceTimer);
    this.socket = null;
    this.setState("closed");
    if (this.stopped) return;
    if (code === CLOSE_POLICY) {
      // Refused token or session: retrying would only repeat the refusal.
      this.stopped = true;
      this.opts.clearToken?.();
      this.opts.onAuthRefused?.();
      return;
    }
    const setT = this.opts.setTimeoutImpl ?? setTimeout;
    const delay = computeBackoffMs(this.attempt, this.opts.random ?? Math.random);
    this.attempt += 1;
    let fired = false;
    const handle = setT(() => {
      fired = true;
      this.reconnectTimer = null;
      if (!this.stopped) this.connect();
    }, delay);
    // A timer double may run the callback at once; then there is nothing pending to remember.
    if (!fired) this.reconnectTimer = handle;
  }
}
