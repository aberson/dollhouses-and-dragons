// The parent page driven like a user: the real ParentApp with its real request wrapper and the
// browser's sessionStorage (jsdom); only fetch is replaced by a fake server.

import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TOKEN_HEADER, TOKEN_STORAGE_KEY } from "../shared/api";
import { installFakeWebSocket } from "../shared/fakeSocket.testutil";
import ParentApp, { chooseScreen } from "./App";

const TOKEN = "T".repeat(43);
const PIN = "97531864";

interface Call {
  url: string;
  method: string;
  headers: Headers;
  body: unknown;
}

type Route = (call: Call) => Response;

function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function apiError(status: number, code: string, headers: Record<string, string> = {}): Response {
  return json(status, { error: { code, message: `${code} message` } }, headers);
}

// Routes every signed-in page load makes, unless a test names its own: no session is open yet,
// so the Setup page shows and lists the campaigns.
const DEFAULT_ROUTES: Record<string, Route> = {
  "GET /api/sessions/current": () => apiError(404, "no_open_session"),
  "GET /api/campaigns": () => json(200, []),
};

// Answers "METHOD /path" from `routes`; anything else is a JSON 404. Returns the calls made.
function fakeServer(routes: Record<string, Route>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const call: Call = {
      url: input,
      method: init.method ?? "GET",
      headers: new Headers(init.headers),
      body: init.body === undefined ? undefined : JSON.parse(String(init.body)),
    };
    calls.push(call);
    const key = `${call.method} ${input}`;
    const route = routes[key] ?? DEFAULT_ROUTES[key];
    return route === undefined ? apiError(404, "not_found") : route(call);
  });
  return calls;
}

function storedToken(): string | null {
  return window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
}

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
  installFakeWebSocket(vi.stubGlobal);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("chooseScreen", () => {
  it("waits for the status probe", () => {
    expect(chooseScreen(null, null)).toBe("loading");
    expect(chooseScreen("token", null)).toBe("loading");
  });

  it("shows PIN setup when no PIN is set, even with a stale token", () => {
    expect(chooseScreen(null, false)).toBe("setup");
    expect(chooseScreen("old-token", false)).toBe("setup");
  });

  it("shows PIN login when a PIN is set and there is no token", () => {
    expect(chooseScreen(null, true)).toBe("login");
  });

  it("is signed in with a token once a PIN exists", () => {
    expect(chooseScreen("token", true)).toBe("signed-in");
  });
});

describe("ParentApp", () => {
  it("with no PIN set: setting one stores the token for the session and signs in", async () => {
    const calls = fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: false }),
      "POST /api/auth/pin/setup": () => json(200, { token: TOKEN }),
      "GET /api/campaigns": () => json(200, []),
    });
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.type(await screen.findByTestId("pin-setup-pin-input"), PIN);
    await user.type(screen.getByTestId("pin-setup-confirm-input"), PIN);
    await user.click(screen.getByTestId("pin-setup-submit"));

    expect(await screen.findByTestId("signed-in")).toBeTruthy();
    expect(storedToken()).toBe(TOKEN);
    expect(window.localStorage.length).toBe(0);
    expect(calls.find((c) => c.url === "/api/auth/pin/setup")?.body).toEqual({ pin: PIN });
    // The next API calls carry the stored token in the header.
    expect(await screen.findByTestId("setup-page")).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.url === "/api/campaigns")).toBe(true));
    const campaigns = calls.find((c) => c.url === "/api/campaigns");
    expect(campaigns?.headers.get(TOKEN_HEADER)).toBe(TOKEN);
  });

  it("with a PIN set: signing in stores the token for the session", async () => {
    const calls = fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: true }),
      "POST /api/auth/pin/login": () => json(200, { token: TOKEN }),
      "GET /api/campaigns": () => json(200, []),
    });
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.type(await screen.findByTestId("pin-login-pin-input"), PIN);
    await user.click(screen.getByTestId("pin-login-submit"));

    expect(await screen.findByTestId("signed-in")).toBeTruthy();
    expect(storedToken()).toBe(TOKEN);
    expect(window.localStorage.length).toBe(0);
    expect(calls.find((c) => c.url === "/api/auth/pin/login")?.body).toEqual({ pin: PIN });
  });

  it("a wrong PIN shows the error and stores nothing", async () => {
    const calls = fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: true }),
      "POST /api/auth/pin/login": () => apiError(401, "pin_invalid"),
    });
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.type(await screen.findByTestId("pin-login-pin-input"), "1111");
    await user.click(screen.getByTestId("pin-login-submit"));

    const error = await screen.findByTestId("pin-login-form-error");
    expect(error.textContent).toMatch(/Wrong PIN/);
    expect(storedToken()).toBeNull();
    expect(window.localStorage.length).toBe(0);
    expect(screen.queryByTestId("signed-in")).toBeNull();
    expect(calls.some((c) => c.url === "/api/campaigns")).toBe(false);
  });

  it("a lockout disables the form and shows the countdown", async () => {
    fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: true }),
      "POST /api/auth/pin/login": () => apiError(423, "pin_locked", { "Retry-After": "900" }),
    });
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.type(await screen.findByTestId("pin-login-pin-input"), "1111");
    await user.click(screen.getByTestId("pin-login-submit"));

    expect((await screen.findByTestId("pin-login-countdown")).textContent).toContain("15:00");
    expect((screen.getByTestId("pin-login-submit") as HTMLButtonElement).disabled).toBe(true);
    expect(storedToken()).toBeNull();
  });

  it("a token kept earlier in this browser session is used without signing in again", async () => {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, TOKEN);
    const calls = fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: true }),
      "GET /api/campaigns": () => json(200, [{ id: "adventure-1" }]),
    });
    render(<ParentApp />);
    expect(await screen.findByTestId("setup-page")).toBeTruthy();
    const current = calls.find((c) => c.url === "/api/sessions/current");
    expect(current?.headers.get(TOKEN_HEADER)).toBe(TOKEN);
  });

  it("a token the server refuses is forgotten and the parent signs in again", async () => {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, TOKEN);
    fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: true }),
      "GET /api/sessions/current": () => apiError(401, "auth_invalid"),
    });
    render(<ParentApp />);
    expect(await screen.findByTestId("pin-login")).toBeTruthy();
    expect(storedToken()).toBeNull();
  });

  it("signing out forgets the token", async () => {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, TOKEN);
    fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: true }),
      "GET /api/campaigns": () => json(200, []),
    });
    const user = userEvent.setup();
    render(<ParentApp />);
    await screen.findByTestId("signed-in");
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByTestId("pin-login")).toBeTruthy();
    expect(storedToken()).toBeNull();
  });

  it("setup answered 'a PIN is already set' switches to sign-in", async () => {
    fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: false }),
      "POST /api/auth/pin/setup": () => apiError(409, "pin_already_set"),
    });
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.type(await screen.findByTestId("pin-setup-pin-input"), PIN);
    await user.type(screen.getByTestId("pin-setup-confirm-input"), PIN);
    await user.click(screen.getByTestId("pin-setup-submit"));
    expect(await screen.findByTestId("pin-login")).toBeTruthy();
    expect(storedToken()).toBeNull();
  });

  it("sign-in answered 'no PIN is set' switches to setup", async () => {
    fakeServer({
      "GET /api/auth/status": () => json(200, { pin_set: true }),
      "POST /api/auth/pin/login": () => apiError(412, "pin_not_set"),
    });
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.type(await screen.findByTestId("pin-login-pin-input"), PIN);
    await user.click(screen.getByTestId("pin-login-submit"));
    expect(await screen.findByTestId("pin-setup")).toBeTruthy();
  });

  it("shows an error when the server cannot be reached", async () => {
    vi.stubGlobal("fetch", async () => {
      throw new TypeError("Failed to fetch");
    });
    render(<ParentApp />);
    expect((await screen.findByRole("alert")).textContent).toContain("Failed to fetch");
  });
});
