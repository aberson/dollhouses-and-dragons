// Child screen WebSocket client: the shared client (shared/wsClient.ts) subscribed to
// session.state only, authenticated with the device's child token from pairing.
//
// On a policy close (1008: the session the device was paired with has ended, or its token was
// revoked or expired) it stops reconnecting, clears the token (pass clearToken) and calls
// onAuthRefused so the screen goes back to pairing.

import type { Topic } from "../shared/types";
import { WsClient } from "../shared/wsClient";
import type { WsClientOptions } from "../shared/wsClient";

export type { Envelope, WsClientOptions, WsState } from "../shared/wsClient";

// A child token may subscribe only to session.state (src/dnd/ws/topics.py TOPIC_SCOPES;
// tests/test_ws.py checks this list).
export const CHILD_TOPICS: readonly Topic[] = ["session.state"];

export const CHILD_SILENCE_MS = 60_000;

export class ChildWsClient extends WsClient {
  constructor(options: WsClientOptions) {
    super({ ...options, silenceMs: CHILD_SILENCE_MS }, CHILD_TOPICS);
  }
}
