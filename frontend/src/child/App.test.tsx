// The child screen driven like a user: the real ChildApp with its real request wrapper and
// WebSocket client; fetch is a fake server and WebSocket a fake socket.

import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CHILD_TOKEN_STORAGE_KEY, TOKEN_HEADER, TOKEN_STORAGE_KEY } from "../shared/api";
import { installFakeWebSocket } from "../shared/fakeSocket.testutil";
import type { FakeSocket } from "../shared/fakeSocket.testutil";
import { apiError, callsTo, fakeServer, json } from "../shared/fakeServer.testutil";
import type { ChildView } from "../shared/types";
import ChildApp from "./App";
import { initials } from "./components/SeatHeader";

const CHILD_TOKEN = "C".repeat(43);

function childView(overrides: Partial<ChildView> = {}): ChildView {
  return {
    status: "lobby",
    version: 3,
    view_mode: "per-child",
    me: { seat: "p1", name: "Captain Pebble", avatar_url: null },
    party: [],
    scene_title: "",
    main_image_url: null,
    action_set: null,
    turn: null,
    ...overrides,
  };
}

function signal(version: number) {
  return { topic: "session.state", ts: "2026-12-29T18:00:00Z", payload: { version }, schema_version: 1 };
}

let sockets: FakeSocket[];

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
  sockets = installFakeWebSocket(vi.stubGlobal);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("initials", () => {
  it("takes the first letter of up to two words", () => {
    expect(initials("Captain Pebble")).toBe("CP");
    expect(initials("zip")).toBe("Z");
    expect(initials("Lady Fizz the Third")).toBe("LF");
    expect(initials("  baron.  biscuit ")).toBe("BB");
    expect(initials("\u00e9lan vital")).toBe("\u00c9V");
  });

  it("is a question mark with no name or no letters", () => {
    expect(initials(null)).toBe("?");
    expect(initials("!!! ???")).toBe("?");
  });
});

describe("ChildApp", () => {
  it("pairs with a code, keeps only the child token, and shows its seat", async () => {
    const calls = fakeServer({
      "POST /api/auth/pair": () => json(200, { token: CHILD_TOKEN, seat: "p1" }),
      "GET /api/child/view": () => json(200, childView()),
    });
    const user = userEvent.setup();
    render(<ChildApp />);
    const input = await screen.findByTestId("pair-code-input");
    // Only digits, at most four.
    await user.type(input, "48a21x9");
    expect((input as HTMLInputElement).value).toBe("4821");
    await user.click(screen.getByTestId("pair-submit"));

    expect((await screen.findByTestId("seat-name")).textContent).toBe("Captain Pebble");
    expect(screen.getByTestId("seat-avatar").textContent).toBe("CP");
    expect(screen.getByTestId("child-main").textContent).toBe("");
    expect(callsTo(calls, "POST", "/api/auth/pair")[0]!.body).toEqual({ code: "4821" });
    expect(callsTo(calls, "GET", "/api/child/view")[0]!.headers.get(TOKEN_HEADER)).toBe(
      CHILD_TOKEN,
    );
    // The device holds its child token (session storage, its own key) and nothing else.
    expect(window.sessionStorage.getItem(CHILD_TOKEN_STORAGE_KEY)).toBe(CHILD_TOKEN);
    expect(window.sessionStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull();
    expect(window.sessionStorage.length).toBe(1);
    expect(window.localStorage.length).toBe(0);
    // It never calls a parent route.
    for (const call of calls) {
      expect(["/api/auth/pair", "/api/child/view"]).toContain(call.url);
    }
    // The socket authenticates with the child token and asks only for session.state.
    act(() => sockets[0]!.triggerOpen());
    expect(sockets[0]!.sent.map((m) => JSON.parse(m))).toEqual([
      { type: "auth", token: CHILD_TOKEN },
      { type: "subscribe", topics: ["session.state"] },
    ]);
  });

  it("before a character is set it shows a placeholder, not the parent's label", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    fakeServer({
      "GET /api/child/view": () =>
        json(200, childView({ me: { seat: "p1", name: null, avatar_url: null } })),
    });
    render(<ChildApp />);
    expect((await screen.findByTestId("seat-name")).textContent).toBe("Waiting for a name");
    expect(screen.getByTestId("seat-avatar").textContent).toBe("?");
  });

  it("a wrong code says so plainly and keeps the pairing screen", async () => {
    fakeServer({
      "POST /api/auth/pair": () => apiError(401, "pair_code_invalid"),
    });
    const user = userEvent.setup();
    render(<ChildApp />);
    await user.type(await screen.findByTestId("pair-code-input"), "1111");
    await user.click(screen.getByTestId("pair-submit"));
    expect((await screen.findByTestId("pair-error")).textContent).toMatch(/did not work/);
    expect((screen.getByTestId("pair-code-input") as HTMLInputElement).value).toBe("");
    expect(window.sessionStorage.length).toBe(0);
    expect(sockets).toHaveLength(0);
  });

  it("a lockout says how long to wait and disables the button", async () => {
    fakeServer({
      "POST /api/auth/pair": () => apiError(423, "pair_locked", { "Retry-After": "900" }),
    });
    const user = userEvent.setup();
    render(<ChildApp />);
    await user.type(await screen.findByTestId("pair-code-input"), "1111");
    await user.click(screen.getByTestId("pair-submit"));
    expect((await screen.findByTestId("pair-error")).textContent).toContain("15 minutes");
    expect((screen.getByTestId("pair-submit") as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId("pair-code-input") as HTMLInputElement).disabled).toBe(true);
  });

  it("cancelled codes ask for a new one", async () => {
    fakeServer({ "POST /api/auth/pair": () => apiError(409, "pair_codes_cancelled") });
    const user = userEvent.setup();
    render(<ChildApp />);
    await user.type(await screen.findByTestId("pair-code-input"), "1111");
    await user.click(screen.getByTestId("pair-submit"));
    expect((await screen.findByTestId("pair-error")).textContent).toMatch(/new code/);
  });

  it("a party screen shows every seat", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    fakeServer({
      "GET /api/child/view": () =>
        json(
          200,
          childView({
            view_mode: "party",
            me: null,
            party: [
              { seat: "p1", name: "Captain Pebble", avatar_url: null },
              { seat: "p2", name: null, avatar_url: null },
            ],
          }),
        ),
    });
    render(<ChildApp />);
    expect((await screen.findByTestId("party-name-p1")).textContent).toBe("Captain Pebble");
    expect(screen.getByTestId("party-avatar-p1").textContent).toBe("CP");
    expect(screen.getByTestId("party-name-p2").textContent).toBe("Waiting for a name");
    expect(screen.queryByTestId("seat-header")).toBeNull();
  });

  it("re-reads its view on each session.state signal and after a reconnect", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    let view = childView({ me: { seat: "p1", name: null, avatar_url: null } });
    const calls = fakeServer({ "GET /api/child/view": () => json(200, view) });
    render(<ChildApp />);
    await screen.findByTestId("seat-header");
    view = childView();
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
      sockets[0]!.triggerMessage(signal(4));
    });
    await waitFor(() => expect(screen.getByTestId("seat-name").textContent).toBe("Captain Pebble"));
    const afterSignal = callsTo(calls, "GET", "/api/child/view").length;
    expect(afterSignal).toBe(2);

    view = childView({ me: { seat: "p1", name: "Lady Fizz", avatar_url: null } });
    act(() => sockets[0]!.triggerClose(1006));
    await waitFor(() => expect(sockets.length).toBe(2), { timeout: 3000 });
    act(() => {
      sockets[1]!.triggerOpen();
      sockets[1]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() => expect(screen.getByTestId("seat-name").textContent).toBe("Lady Fizz"));
  });

  it("goes back to pairing when the session ends (close 1008) and clears the token", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    fakeServer({ "GET /api/child/view": () => json(200, childView()) });
    render(<ChildApp />);
    await screen.findByTestId("seat-header");
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
      sockets[0]!.triggerClose(1008);
    });
    expect(await screen.findByTestId("pair-screen")).toBeTruthy();
    expect(window.sessionStorage.getItem(CHILD_TOKEN_STORAGE_KEY)).toBeNull();
    expect(sockets).toHaveLength(1);
  });

  it("goes back to pairing when the view is refused: token no longer valid", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    fakeServer({ "GET /api/child/view": () => apiError(401, "auth_invalid") });
    render(<ChildApp />);
    expect(await screen.findByTestId("pair-screen")).toBeTruthy();
    expect(window.sessionStorage.getItem(CHILD_TOKEN_STORAGE_KEY)).toBeNull();
  });

  it("goes back to pairing when the view is refused: seat no longer in the session", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    fakeServer({ "GET /api/child/view": () => apiError(403, "child_seat_gone") });
    render(<ChildApp />);
    expect(await screen.findByTestId("pair-screen")).toBeTruthy();
    expect(window.sessionStorage.getItem(CHILD_TOKEN_STORAGE_KEY)).toBeNull();
  });

  it("never reads the parent's token, even when one is in this browser", async () => {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, "P".repeat(43));
    const calls = fakeServer({});
    render(<ChildApp />);
    expect(await screen.findByTestId("pair-screen")).toBeTruthy();
    expect(calls).toHaveLength(0);
    expect(sockets).toHaveLength(0);
  });
});
