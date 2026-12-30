// The connection rules live in shared/wsClient.ts (tested in shared/wsClient.test.ts); these
// tests check the child wrapper's wiring.
import { describe, expect, it } from "vitest";

import { memoryTokenStore } from "../shared/api";
import { asWs, makeFakeSocket, recordingTimers } from "../shared/fakeSocket.testutil";
import type { FakeSocket } from "../shared/fakeSocket.testutil";
import { CLOSE_POLICY } from "../shared/wsClient";
import { CHILD_TOPICS, ChildWsClient } from "./ws";
import type { Envelope, WsClientOptions } from "./ws";

function client(overrides: Partial<WsClientOptions> = {}): {
  client: ChildWsClient;
  socks: FakeSocket[];
} {
  const socks: FakeSocket[] = [];
  const c = new ChildWsClient({
    url: "ws://192.168.1.20:8420/ws",
    getToken: () => "child-tok",
    onEnvelope: () => undefined,
    socketFactory: (url) => {
      const s = makeFakeSocket(url);
      socks.push(s);
      return asWs(s);
    },
    ...overrides,
  });
  return { client: c, socks };
}

describe("ChildWsClient", () => {
  it("subscribes only to session.state, auth first; the token is not in the URL", () => {
    expect(CHILD_TOPICS).toEqual(["session.state"]);
    const { client: c, socks } = client();
    c.start();
    socks[0]!.triggerOpen();
    expect(socks[0]!.url).not.toContain("child-tok");
    expect(socks[0]!.sent.map((s) => JSON.parse(s))).toEqual([
      { type: "auth", token: "child-tok" },
      { type: "subscribe", topics: ["session.state"] },
    ]);
  });

  it("delivers session.state envelopes", () => {
    const seen: Envelope[] = [];
    const { client: c, socks } = client({ onEnvelope: (e) => seen.push(e) });
    c.start();
    socks[0]!.triggerOpen();
    socks[0]!.triggerMessage({
      topic: "session.state",
      ts: "2026-12-29T10:00:00Z",
      payload: { version: 9 },
      schema_version: 1,
    });
    expect(seen.map((e) => e.payload)).toEqual([{ version: 9 }]);
  });

  it("a session-ended close (1008) clears the token, stops and goes back to pairing", () => {
    const tokens = memoryTokenStore();
    tokens.set("child-tok");
    const delays: number[] = [];
    let backToPairing = 0;
    const { client: c, socks } = client({
      getToken: tokens.get,
      clearToken: tokens.clear,
      onAuthRefused: () => {
        backToPairing += 1;
      },
      setTimeoutImpl: recordingTimers(delays),
    });
    c.start();
    socks[0]!.triggerOpen();
    socks[0]!.triggerMessage({ type: "ready" });
    socks[0]!.triggerClose(CLOSE_POLICY);
    expect(tokens.get()).toBeNull();
    expect(backToPairing).toBe(1);
    expect(delays).toEqual([]);
    expect(socks).toHaveLength(1);
  });
});
