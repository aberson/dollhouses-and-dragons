// Test helper (imported only by *.test.tsx): replace fetch with a fake server so the real pages,
// with their real request wrapper, can be driven like a user.

import { vi } from "vitest";

export interface Call {
  url: string;
  method: string;
  headers: Headers;
  body: unknown;
}

export type Route = (call: Call) => Response;

export function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

export function apiError(
  status: number,
  code: string,
  headers: Record<string, string> = {},
  message = `${code} message`,
): Response {
  return json(status, { error: { code, message } }, headers);
}

// Answers "METHOD /path" from `routes` (looked up on every call, so a test may change them);
// anything else is a JSON 404 `not_found`. Returns the calls made, in order.
export function fakeServer(routes: Record<string, Route>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const call: Call = {
      url: input,
      method: init.method ?? "GET",
      headers: new Headers(init.headers),
      body: init.body === undefined ? undefined : JSON.parse(String(init.body)),
    };
    calls.push(call);
    const route = routes[`${call.method} ${input}`];
    return route === undefined ? apiError(404, "not_found") : route(call);
  });
  return calls;
}

export function callsTo(calls: Call[], method: string, url: string): Call[] {
  return calls.filter((c) => c.method === method && c.url === url);
}
