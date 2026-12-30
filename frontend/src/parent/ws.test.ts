// The connection rules live in shared/wsClient.ts (tested in shared/wsClient.test.ts); these
// tests check the parent wrapper's wiring.
import { describe, expect, it } from "vitest";

import { asWs, makeFakeSocket, recordingTimers } from "../shared/fakeSocket.testutil";
import type { FakeSocket } from "../shared/fakeSocket.testutil";
import { memoryTokenStore } from "../shared/api";
import { TOPICS } from "../shared/types";
import { CLOSE_POLICY, PARENT_TOPICS, ParentWsClient } from "./ws";
import type { WsClientOptions } from "./ws";

function client(overrides: Partial<WsClientOptions> = {}): {
  client: ParentWsClient;
  socks: FakeSocket[];
} {
  const socks: FakeSocket[] = [];
  const c = new ParentWsClient({
    url: "ws://127.0.0.1:8420/ws",
    getToken: () => "tok-1",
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

describe("ParentWsClient", () => {
  it("subscribes to every topic by default", () => {
    expect(PARENT_TOPICS).toEqual(TOPICS);
    const { client: c, socks } = client();
    c.start();
    socks[0]!.triggerOpen();
    expect(socks[0]!.sent.map((s) => JSON.parse(s))).toEqual([
      { type: "auth", token: "tok-1" },
      { type: "subscribe", topics: [...TOPICS] },
    ]);
  });

  it("an expired or revoked token (1008) clears the token, stops and asks for PIN login", () => {
    const tokens = memoryTokenStore();
    tokens.set("tok-1");
    const delays: number[] = [];
    let backToLogin = 0;
    const { client: c, socks } = client({
      getToken: tokens.get,
      clearToken: tokens.clear,
      onAuthRefused: () => {
        backToLogin += 1;
      },
      setTimeoutImpl: recordingTimers(delays),
    });
    c.start();
    socks[0]!.triggerOpen();
    socks[0]!.triggerMessage({ type: "ready" });
    socks[0]!.triggerClose(CLOSE_POLICY);
    expect(tokens.get()).toBeNull();
    expect(backToLogin).toBe(1);
    expect(delays).toEqual([]);
  });
});
