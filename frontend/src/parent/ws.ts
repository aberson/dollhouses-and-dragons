// Parent page WebSocket client: the shared client (shared/wsClient.ts) subscribed to every topic.
//
// On a policy close (1008: the parent token expired or was revoked) it stops reconnecting, clears
// the token (pass clearToken, e.g. the ApiClient's tokens.clear) and calls onAuthRefused so the
// page goes back to PIN login.

import { TOPICS } from "../shared/types";
import type { Topic } from "../shared/types";
import { WsClient } from "../shared/wsClient";
import type { WsClientOptions } from "../shared/wsClient";

export {
  assertCleanWsUrl,
  BASE_BACKOFF_MS,
  CLOSE_POLICY,
  computeBackoffMs,
  MAX_BACKOFF_MS,
} from "../shared/wsClient";
export type { Envelope, WsClientOptions, WsState } from "../shared/wsClient";

// The parent may subscribe to every topic (src/dnd/ws/topics.py TOPIC_SCOPES; tests/test_ws.py
// checks this line).
export const PARENT_TOPICS: readonly Topic[] = TOPICS;

export class ParentWsClient extends WsClient {
  constructor(options: WsClientOptions) {
    super(options, PARENT_TOPICS);
  }
}
