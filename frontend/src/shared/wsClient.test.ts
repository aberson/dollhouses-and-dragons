import { describe, expect, it, vi } from "vitest";

import { ChildWsClient } from "../child/ws";
import { ParentWsClient } from "../parent/ws";
import { wsUrl } from "./api";
import { asWs, immediateTimers, makeFakeSocket, recordingTimers } from "./fakeSocket.testutil";
import type { FakeSocket } from "./fakeSocket.testutil";
import type { Topic } from "./types";
import {
  assertCleanWsUrl,
  BASE_BACKOFF_MS,
  CLOSE_POLICY,
  computeBackoffMs,
  WsClient,
} from "./wsClient";
import type { Envelope, WsClientOptions } from "./wsClient";

const TOPICS_UNDER_TEST: readonly Topic[] = ["session.state", "notices"];
const READY = { type: "ready", scope: "parent", seat: null, topics: [], allowed: [] };

function client(overrides: Partial<WsClientOptions> = {}): {
  client: WsClient;
  socks: FakeSocket[];
} {
  const socks: FakeSocket[] = [];
  const c = new WsClient(
    {
      url: "ws://127.0.0.1:8420/ws",
      getToken: () => "tok-1",
      onEnvelope: () => undefined,
      socketFactory: (url) => {
        const s = makeFakeSocket(url);
        socks.push(s);
        return asWs(s);
      },
      ...overrides,
    },
    TOPICS_UNDER_TEST,
  );
  return { client: c, socks };
}

describe("computeBackoffMs", () => {
  it("never returns a non-positive delay", () => {
    for (let i = 0; i < 10; i += 1) {
      expect(computeBackoffMs(i, () => Math.random())).toBeGreaterThan(0);
    }
    expect(computeBackoffMs(-5, () => 0)).toBeGreaterThan(0);
  });

  it("doubles at the median and caps at 30s", () => {
    const med = (n: number): number => computeBackoffMs(n, () => 0.5);
    expect([0, 1, 2, 3, 4, 5, 6, 99].map(med)).toEqual([
      1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000, 30_000,
    ]);
  });

  it("stays inside the +/-25% jitter band", () => {
    const base = BASE_BACKOFF_MS[2]!;
    const min = computeBackoffMs(2, () => 0);
    const max = computeBackoffMs(2, () => 0.999_999);
    expect(min).toBe(Math.round(base * 0.75));
    expect(max).toBe(Math.round(base * (1 + 0.25 * (2 * 0.999_999 - 1))));
    expect(min).toBeLessThan(base);
    expect(max).toBeGreaterThan(base);
  });
});

describe("the WebSocket URL", () => {
  it("is ws://<page host>/ws with no token or query", () => {
    expect(wsUrl({ protocol: "http:", host: "192.168.1.20:8420" })).toBe(
      "ws://192.168.1.20:8420/ws",
    );
    expect(wsUrl({ protocol: "http:", host: "127.0.0.1:4420" })).toBe("ws://127.0.0.1:4420/ws");
  });

  it("refuses a URL with a query string or fragment", () => {
    expect(() => assertCleanWsUrl("ws://x/ws?token=abc")).toThrow();
    expect(() => assertCleanWsUrl("ws://x/ws#abc")).toThrow();
    expect(() => client({ url: "ws://x/ws?token=abc" })).toThrow();
  });

  it("opens the socket on the clean URL and never puts the token in it", () => {
    const { client: c, socks } = client({ getToken: () => "secret-token" });
    c.start();
    expect(socks[0]!.url).toBe("ws://127.0.0.1:8420/ws");
    expect(socks[0]!.url).not.toContain("secret-token");
  });
});

describe("WsClient", () => {
  it.each([["child", true], ["parent", false]] as const)(
    "watches for silence only on the child socket (%s)", (_role, child) => {
      vi.useFakeTimers();
      const socks: FakeSocket[] = [];
      const calls: string[] = [];
      const Client = child ? ChildWsClient : ParentWsClient;
      const socket = new Client({
        url: "ws://127.0.0.1/ws",
        getToken: () => "token",
        onEnvelope: () => undefined,
        random: () => 0.5,
        clearToken: () => calls.push("clear"),
        onAuthRefused: () => calls.push("refused"),
        socketFactory: (url) => {
          const fake = makeFakeSocket(url);
          socks.push(fake);
          return asWs(fake);
        },
      });
      try {
        socket.start();
        socks[0]!.triggerOpen();
        for (let i = 0; i < 4; i++) {
          vi.advanceTimersByTime(20_000);
          socks[0]!.triggerMessage({ type: "ping" });
        }
        vi.advanceTimersByTime(59_999);
        expect(socks[0]!.closed).toBe(false);
        vi.advanceTimersByTime(1_001);
        expect(socks[0]!.closed).toBe(child);
        expect(socks).toHaveLength(child ? 2 : 1);
        if (child) {
          socks[1]!.triggerClose(1008);
          vi.advanceTimersByTime(120_000);
          expect(calls).toEqual(["clear", "refused"]);
          expect(socks).toHaveLength(2);
        }
      } finally {
        socket.stop();
        vi.useRealTimers();
      }
    },
  );

  it("on open sends auth first, then subscribe; it is open only after ready", () => {
    const { client: c, socks } = client();
    c.start();
    socks[0]!.triggerOpen();
    expect(socks[0]!.sent.map((s) => JSON.parse(s))).toEqual([
      { type: "auth", token: "tok-1" },
      { type: "subscribe", topics: [...TOPICS_UNDER_TEST] },
    ]);
    expect(c.getState()).toBe("connecting");
    socks[0]!.triggerMessage(READY);
    expect(c.getState()).toBe("open");
  });

  it("re-reads the token on every reconnect, never a cached copy", () => {
    let token: string | null = "tok-1";
    const { client: c, socks } = client({
      getToken: () => token,
      setTimeoutImpl: immediateTimers(),
      random: () => 0.5,
    });
    c.start();
    socks[0]!.triggerOpen();
    socks[0]!.triggerMessage(READY);
    token = "tok-2";
    socks[0]!.triggerClose();
    socks[1]!.triggerOpen();
    token = "tok-3";
    socks[1]!.triggerClose();
    socks[2]!.triggerOpen();
    expect(socks.map((s) => JSON.parse(s.sent[0]!).token)).toEqual(["tok-1", "tok-2", "tok-3"]);
  });

  it("reconnects with growing backoff and resets it only after the server's ready", () => {
    const delays: number[] = [];
    const { client: c, socks } = client({
      setTimeoutImpl: immediateTimers(delays),
      random: () => 0.5,
    });
    c.start();
    socks[0]!.triggerClose();
    socks[1]!.triggerClose();
    socks[2]!.triggerClose();
    expect(delays).toEqual([1_000, 2_000, 4_000]);
    socks[3]!.triggerOpen();
    socks[3]!.triggerMessage(READY);
    socks[3]!.triggerClose();
    expect(delays[3]).toBe(1_000);
  });

  it("does not reset the backoff on a socket that opens but is closed before ready", () => {
    const delays: number[] = [];
    const { client: c, socks } = client({
      setTimeoutImpl: immediateTimers(delays),
      random: () => 0.5,
    });
    c.start();
    for (let i = 0; i < 7; i += 1) {
      socks[i]!.triggerOpen(); // the upgrade succeeds, the auth reply never comes
      socks[i]!.triggerClose(1011);
    }
    expect(delays).toEqual([1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000]);
  });

  it.each([
    ["after open, before ready (token refused)", false],
    ["after ready (token revoked, expired or session ended)", true],
  ])("a policy close %s stops reconnecting and tells the page", (_label, ready) => {
    const delays: number[] = [];
    const calls: string[] = [];
    const { client: c, socks } = client({
      setTimeoutImpl: recordingTimers(delays),
      clearToken: () => calls.push("clearToken"),
      onAuthRefused: () => calls.push("onAuthRefused"),
    });
    c.start();
    socks[0]!.triggerOpen();
    if (ready) socks[0]!.triggerMessage(READY);
    socks[0]!.triggerClose(CLOSE_POLICY);
    expect(delays).toEqual([]);
    expect(socks).toHaveLength(1);
    expect(calls).toEqual(["clearToken", "onAuthRefused"]);
    expect(c.getState()).toBe("closed");
    // start() begins again (a new token was obtained).
    c.start();
    expect(socks).toHaveLength(2);
  });

  it.each([1000, 1006, 1009, 1011, 1013])("a %s close retries and does not refuse", (code) => {
    const delays: number[] = [];
    const onAuthRefused = vi.fn();
    const { client: c, socks } = client({
      setTimeoutImpl: recordingTimers(delays),
      onAuthRefused,
      random: () => 0.5,
    });
    c.start();
    socks[0]!.triggerOpen();
    socks[0]!.triggerClose(code);
    expect(delays).toEqual([1_000]);
    expect(onAuthRefused).not.toHaveBeenCalled();
  });

  it("fires onReady on every accepted auth, the first included, and never before ready", () => {
    const onReady = vi.fn();
    const { client: c, socks } = client({
      onReady,
      setTimeoutImpl: immediateTimers(),
      random: () => 0.5,
    });
    c.start();
    socks[0]!.triggerOpen();
    expect(onReady).not.toHaveBeenCalled();
    socks[0]!.triggerMessage(READY);
    expect(onReady).toHaveBeenCalledTimes(1);
    socks[0]!.triggerClose();
    socks[1]!.triggerOpen();
    expect(onReady).toHaveBeenCalledTimes(1);
    socks[1]!.triggerMessage(READY);
    expect(onReady).toHaveBeenCalledTimes(2);
  });

  it("does not fire onReady for a socket refused before ready", () => {
    const onReady = vi.fn();
    const { client: c, socks } = client({ onReady, setTimeoutImpl: recordingTimers([]) });
    c.start();
    socks[0]!.triggerOpen();
    socks[0]!.triggerClose(CLOSE_POLICY);
    expect(onReady).not.toHaveBeenCalled();
  });

  it("with no token sends nothing, closes and retries later", () => {
    const delays: number[] = [];
    const { client: c, socks } = client({
      getToken: () => null,
      setTimeoutImpl: recordingTimers(delays),
      random: () => 0.5,
    });
    c.start();
    socks[0]!.triggerOpen();
    expect(socks[0]!.sent).toEqual([]);
    expect(socks[0]!.closed).toBe(true);
    socks[0]!.triggerClose(1005);
    expect(delays).toEqual([1_000]);
  });

  it("start() while connected or waiting to reconnect opens no second socket", () => {
    const delays: number[] = [];
    const { client: c, socks } = client({ setTimeoutImpl: recordingTimers(delays) });
    c.start();
    c.start();
    expect(socks).toHaveLength(1);
    socks[0]!.triggerClose();
    expect(delays).toHaveLength(1);
    c.start();
    expect(socks).toHaveLength(1);
  });

  it("answers ping with pong", () => {
    const { client: c, socks } = client();
    c.start();
    socks[0]!.triggerOpen();
    socks[0]!.triggerMessage({ type: "ping", ts: "2026-12-29T10:00:00Z" });
    expect(JSON.parse(socks[0]!.sent.at(-1)!)).toEqual({ type: "pong" });
  });

  it("delivers envelopes and surfaces rejected topics", () => {
    const seen: Envelope[] = [];
    const onRejected = vi.fn();
    const { client: c, socks } = client({ onEnvelope: (e) => seen.push(e), onRejected });
    c.start();
    socks[0]!.triggerOpen();
    socks[0]!.triggerMessage({ type: "subscribed", topics: [], rejected: ["bogus"] });
    socks[0]!.triggerMessage({
      topic: "session.state",
      ts: "2026-12-29T10:00:00Z",
      payload: { version: 4 },
      schema_version: 1,
    });
    expect(onRejected).toHaveBeenCalledWith(["bogus"]);
    expect(seen).toEqual([
      {
        topic: "session.state",
        ts: "2026-12-29T10:00:00Z",
        payload: { version: 4 },
        schema_version: 1,
      },
    ]);
  });

  it("coerces null, array and scalar payloads to {} and ignores junk", () => {
    const seen: Envelope[] = [];
    const { client: c, socks } = client({ onEnvelope: (e) => seen.push(e) });
    c.start();
    socks[0]!.triggerOpen();
    for (const payload of [null, "garbage", 42, [1, 2]]) {
      socks[0]!.triggerMessage({ topic: "notices", ts: "t", payload, schema_version: 1 });
    }
    socks[0]!.triggerMessage("not json");
    socks[0]!.triggerMessage({ no: "topic" });
    expect(seen.map((e) => e.payload)).toEqual([{}, {}, {}, {}]);
  });

  it("after stop() the old socket cannot fire callbacks or reconnect", () => {
    const seen: Envelope[] = [];
    const delays: number[] = [];
    const onAuthRefused = vi.fn();
    const { client: c, socks } = client({
      onEnvelope: (e) => seen.push(e),
      onAuthRefused,
      setTimeoutImpl: recordingTimers(delays),
    });
    c.start();
    socks[0]!.triggerOpen();
    c.stop();
    socks[0]!.triggerMessage({ topic: "session.state", ts: "t", payload: {}, schema_version: 1 });
    socks[0]!.triggerClose(CLOSE_POLICY);
    expect(seen).toHaveLength(0);
    expect(delays).toHaveLength(0);
    expect(onAuthRefused).not.toHaveBeenCalled();
    expect(socks[0]!.closed).toBe(true);
    expect(c.getState()).toBe("closed");
  });
});
