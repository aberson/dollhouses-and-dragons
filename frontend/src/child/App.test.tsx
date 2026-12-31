// The child screen driven like a user: the real ChildApp with its real request wrapper and
// WebSocket client; fetch is a fake server and WebSocket a fake socket.

import { StrictMode } from "react";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiClient, CHILD_TOKEN_STORAGE_KEY, TOKEN_HEADER, TOKEN_STORAGE_KEY } from "../shared/api";
import { installFakeWebSocket } from "../shared/fakeSocket.testutil";
import type { FakeSocket } from "../shared/fakeSocket.testutil";
import {
  apiError,
  callsTo,
  fakeObjectUrls,
  fakeServer,
  json,
  picture,
} from "../shared/fakeServer.testutil";
import type { ChildActionSet, ChildView } from "../shared/types";
import { MAX_BACKOFF_MS } from "../shared/wsClient";
import ChildApp from "./App";
import { installFakeSpeech } from "./fakeSpeech.testutil";
import type { FakeSpeech } from "./fakeSpeech.testutil";
import { TurnBanner } from "./components/TurnBanner";
import { initials } from "./components/SeatHeader";
import { _resetTtsStateForTests } from "./tts";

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

function buttons(overrides: Partial<ChildActionSet> = {}): ChildActionSet {
  return {
    id: "act-7",
    prompt: "Which way?",
    choices: ["Left", "Right"],
    my_pick: null,
    quick: false,
    ...overrides,
  };
}

let sockets: FakeSocket[];
let speech: FakeSpeech;

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
  sockets = installFakeWebSocket(vi.stubGlobal);
  _resetTtsStateForTests();
  speech = installFakeSpeech(vi.stubGlobal);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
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

  it.each([[true, "Your turn"], [false, "Vemlin's turn"]] as const)(
    "shows the server's turn banner (mine: %s)", async (mine, expected) => {
      window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
      fakeServer({ "GET /api/child/view": () => json(200, childView({
        turn: { current_name: "Vemlin", mine },
      })) });
      render(<ChildApp />);
      expect(await screen.findByText(expected)).toBeTruthy();
      expect(speech.spoken()).toEqual(mine ? ["Your turn"] : []);
    },
  );

  it("announces each own turn once and keeps the quiet banner seat-scoped", async () => {
    const urls = fakeObjectUrls();
    try {
      window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
      const path = "/api/files/rilvor/session-001/img-aaaaaaaaaaaa.jpg";
      const view = childView({ me: { seat: "p1", name: "Velmip", avatar_url: path },
        turn: { current_name: "Velmip", mine: true } });
      const calls = fakeServer({ "GET /api/child/view": () => json(200, view), ["GET " + path]: () => picture() });
      render(<ChildApp />);
      await waitFor(() => expect(screen.getByTestId("turn-avatar").getAttribute("src")).toMatch(/^blob:/));
      expect(screen.getByTestId("turn-banner").dataset.mine).toBe("true");
      expect(screen.getByTestId("turn-banner").style.background).toBe("rgb(123, 94, 167)");
      expect(speech.spoken()).toEqual(["Your turn"]);
      act(() => { sockets[0]!.triggerOpen(); sockets[0]!.triggerMessage({ type: "ready" }); });
      await waitFor(() => expect(callsTo(calls, "GET", "/api/child/view")).toHaveLength(2));
      expect(speech.spoken()).toEqual(["Your turn"]);
      view.turn = { current_name: "Rilvor", mine: false };
      act(() => sockets[0]!.triggerMessage(signal(4)));
      await screen.findByText("Rilvor's turn");
      expect(screen.getByTestId("turn-banner").dataset.mine).toBe("false");
      expect(screen.getByTestId("turn-banner").style.background).toBe("rgb(247, 243, 250)");
      expect(screen.getByTestId("turn-seat-icon")).toBeTruthy();
      expect(screen.queryByTestId("turn-avatar")).toBeNull();
      expect(speech.spoken()).toEqual(["Your turn"]);
      view.turn = { current_name: "Velmip", mine: true };
      act(() => sockets[0]!.triggerMessage(signal(5)));
      await waitFor(() => expect(speech.spoken()).toEqual(["Your turn", "Your turn"]));
    } finally {
      cleanup();
      urls.restore();
    }
  });

  it("keeps the parent mirror silent and announces once under strict effects", () => {
    const view = childView({ turn: { current_name: "Rilvor", mine: true } });
    const api = new ApiClient();
    const mirror = render(<StrictMode><TurnBanner api={api} view={view} mirror /></StrictMode>);
    expect(speech.spoken()).toEqual([]);
    mirror.unmount();
    render(<StrictMode><TurnBanner api={api} view={view} /></StrictMode>);
    expect(speech.spoken()).toEqual(["Your turn"]);
  });

  it("uses the acting party seat for the banner when names are shared", async () => {
    const urls = fakeObjectUrls();
    try {
      window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
      const path = "/api/files/rilvor/session-001/img-bbbbbbbbbbbb.jpg";
      const view = childView({ view_mode: "party", me: null, party: [
        { seat: "p1", name: "Velmip", avatar_url: null },
        { seat: "p2", name: "Velmip", avatar_url: path },
      ], turn: { mine: false, current_name: "Velmip", party_seat: "p2" } });
      fakeServer({ "GET /api/child/view": () => json(200, view), ["GET " + path]: () => picture() });
      render(<ChildApp />);
      await waitFor(() => expect(screen.getByTestId("turn-avatar").getAttribute("src")).toMatch(/^blob:/));
      expect(speech.spoken()).toEqual([]);
    } finally {
      cleanup();
      urls.restore();
    }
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
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() => expect(callsTo(calls, "GET", "/api/child/view")).toHaveLength(2));
    view = childView();
    act(() => sockets[0]!.triggerMessage(signal(4)));
    await waitFor(() => expect(screen.getByTestId("seat-name").textContent).toBe("Captain Pebble"));
    expect(callsTo(calls, "GET", "/api/child/view")).toHaveLength(3);

    // The socket drops; the reconnect waits for its backoff (fake timers, no real waiting).
    view = childView({ me: { seat: "p1", name: "Lady Fizz", avatar_url: null } });
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    act(() => sockets[0]!.triggerClose(1006));
    expect(sockets).toHaveLength(1);
    act(() => {
      vi.advanceTimersByTime(MAX_BACKOFF_MS);
    });
    expect(sockets).toHaveLength(2);
    vi.useRealTimers();
    act(() => {
      sockets[1]!.triggerOpen();
      sockets[1]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() => expect(screen.getByTestId("seat-name").textContent).toBe("Lady Fizz"));
  });

  it("re-reads its view when its socket is first accepted, so an early change is not missed", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    let view = childView({ me: { seat: "p1", name: null, avatar_url: null } });
    fakeServer({ "GET /api/child/view": () => json(200, view) });
    render(<ChildApp />);
    await screen.findByTestId("seat-header");
    // A character is set after the first fetch but before the socket is ready: its signal went
    // to nobody. The first ready alone must bring it in.
    view = childView();
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() => expect(screen.getByTestId("seat-name").textContent).toBe("Captain Pebble"));
  });

  it("shows the scene title in the main area until a picture exists", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    const urls = fakeObjectUrls();
    let view = childView({ status: "playing", scene_title: "Mossy Glade" });
    const calls = fakeServer({
      "GET /api/child/view": () => json(200, view),
      "GET /api/files/adventure-1/session-001/img-0123456789ab.jpg": () => picture(),
    });
    render(<ChildApp />);
    expect((await screen.findByTestId("scene-title")).textContent).toBe("Mossy Glade");
    expect(screen.getByTestId("child-main").textContent).toBe("Mossy Glade");
    view = childView({
      status: "playing",
      scene_title: "Mossy Glade",
      main_image_url: "/api/files/adventure-1/session-001/img-0123456789ab.jpg",
    });
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() => expect(callsTo(calls, "GET", "/api/child/view")).toHaveLength(2));
    await screen.findByTestId("main-picture");
    expect(screen.getByTestId("scene-title").textContent).toBe("Mossy Glade");
    expect(screen.getByTestId("main-picture").getAttribute("src")).toBe("blob:fake-1");
    cleanup();
    urls.restore();
  });

  it("one tap on a choice picks it without speaking; its ? button speaks it and does not pick", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    let view = childView({ status: "playing", action_set: buttons() });
    const calls = fakeServer({
      "GET /api/child/view": () => json(200, view),
      "POST /api/child/pick": (call) => {
        const body = call.body as { choice_index: number };
        view = childView({ status: "playing", action_set: buttons({ my_pick: body.choice_index }) });
        return json(200, { version: 9 });
      },
    });
    const user = userEvent.setup();
    render(<ChildApp />);
    expect((await screen.findByTestId("action-prompt")).textContent).toBe("Which way?");
    expect(screen.getByTestId("choice-0").textContent).toBe("Left");
    expect(screen.getByTestId("choice-1").textContent).toBe("Right");

    // One tap on "Right" picks it: one request, nothing spoken.
    await user.click(screen.getByTestId("choice-1"));
    expect(callsTo(calls, "POST", "/api/child/pick").map((c) => c.body)).toEqual([
      { action_set_id: "act-7", choice_index: 1 },
    ]);
    expect(speech.spoken()).toEqual([]);
    expect(callsTo(calls, "POST", "/api/child/pick")[0]!.headers.get(TOKEN_HEADER)).toBe(
      CHILD_TOKEN,
    );
    // The view is re-read and shows the device's own pick.
    await waitFor(() =>
      expect(screen.getByTestId("choice-1").getAttribute("aria-pressed")).toBe("true"),
    );
    expect(screen.getByTestId("choice-0").getAttribute("aria-pressed")).toBe("false");

    // The "?" beside "Left" reads it aloud and does not pick.
    await user.click(screen.getByTestId("choice-read-0"));
    expect(speech.spoken()).toEqual(["Left"]);
    expect(screen.getByTestId("choice-read-0").getAttribute("aria-label")).toBe(
      "Read choice: Left",
    );
    expect(callsTo(calls, "POST", "/api/child/pick")).toHaveLength(1);
    expect(screen.getByTestId("choice-1").getAttribute("aria-pressed")).toBe("true");

    // A tap on another choice changes the pick.
    await user.click(screen.getByTestId("choice-0"));
    expect(callsTo(calls, "POST", "/api/child/pick").map((c) => c.body)).toEqual([
      { action_set_id: "act-7", choice_index: 1 },
      { action_set_id: "act-7", choice_index: 0 },
    ]);
    expect(speech.spoken()).toEqual(["Left"]);
  });

  it("a ? tap stops a read still playing before it speaks", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    fakeServer({
      "GET /api/child/view": () => json(200, childView({ status: "playing", action_set: buttons() })),
    });
    const user = userEvent.setup();
    render(<ChildApp />);
    await user.click(await screen.findByTestId("choice-read-0"));
    expect(speech.spoken()).toEqual(["Left"]);
    // "Left" is still being read when "?" beside "Right" is tapped: it is stopped first.
    speech.synth.speaking = true;
    await user.click(screen.getByTestId("choice-read-1"));
    expect(speech.spoken()).toEqual(["Left", "Right"]);
    expect(speech.synth.cancel).toHaveBeenCalledTimes(1);
    expect(speech.synth.cancel.mock.invocationCallOrder[0]).toBeLessThan(
      speech.synth.speak.mock.invocationCallOrder[1]!,
    );
  });

  it("speech stops when the buttons change, are resolved, or the device unpairs", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    let view = childView({ status: "playing", action_set: buttons() });
    fakeServer({ "GET /api/child/view": () => json(200, view) });
    const user = userEvent.setup();
    render(<ChildApp />);
    await user.click(await screen.findByTestId("choice-read-0"));
    speech.synth.speaking = true;
    expect(speech.synth.cancel).toHaveBeenCalledTimes(0);
    act(() => sockets[0]!.triggerOpen());

    // The parent shows another set.
    view = childView({
      status: "playing",
      action_set: buttons({ id: "act-8", choices: ["Up", "Down"] }),
    });
    act(() => sockets[0]!.triggerMessage(signal(4)));
    await waitFor(() => expect(screen.getByTestId("choice-0").textContent).toBe("Up"));
    expect(speech.synth.cancel).toHaveBeenCalledTimes(1);

    // The parent resolves it.
    view = childView({ status: "playing", action_set: null });
    act(() => sockets[0]!.triggerMessage(signal(5)));
    await waitFor(() => expect(screen.queryByTestId("action-buttons")).toBeNull());
    expect(speech.synth.cancel).toHaveBeenCalledTimes(2);

    // Buttons again, then the session ends and the device unpairs.
    view = childView({ status: "playing", action_set: buttons({ id: "act-9" }) });
    act(() => sockets[0]!.triggerMessage(signal(6)));
    await screen.findByTestId("action-buttons");
    act(() => sockets[0]!.triggerClose(1008));
    expect(await screen.findByTestId("pair-screen")).toBeTruthy();
    expect(speech.synth.cancel).toHaveBeenCalledTimes(3);
  });

  it("a double tap sends one pick", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    let release: () => void = () => undefined;
    const calls = fakeServer({
      "GET /api/child/view": () => json(200, childView({ status: "playing", action_set: buttons() })),
    });
    // Hold the pick response open so both taps land while the first is in flight.
    const fetchFake = globalThis.fetch;
    vi.stubGlobal("fetch", (input: string, init?: RequestInit) => {
      if (input === "/api/child/pick") {
        void fetchFake(input, init);
        return new Promise<Response>((resolve) => {
          release = () => resolve(json(200, { version: 9 }));
        });
      }
      return fetchFake(input, init);
    });
    render(<ChildApp />);
    const choice = await screen.findByTestId("choice-0");
    act(() => {
      choice.click();
      choice.click();
    });
    expect(callsTo(calls, "POST", "/api/child/pick")).toHaveLength(1);
    expect((screen.getByTestId("choice-1") as HTMLButtonElement).disabled).toBe(true);
    await act(async () => release());
    await waitFor(() => expect((screen.getByTestId("choice-1") as HTMLButtonElement).disabled).toBe(false));
  });

  it("a refused pick shows retry; buttons that changed meanwhile are re-read without an error", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    let view = childView({ status: "playing", action_set: buttons() });
    let refusal = apiError(500, "internal_error");
    const calls = fakeServer({
      "GET /api/child/view": () => json(200, view),
      "POST /api/child/pick": () => refusal,
    });
    const user = userEvent.setup();
    render(<ChildApp />);
    await user.click(await screen.findByTestId("choice-0"));
    expect((await screen.findByTestId("choice-error-0")).textContent).toBe("retry?");
    expect((screen.getByTestId("choice-0") as HTMLButtonElement).disabled).toBe(false);

    // The parent resolved the set meanwhile: the pick is refused and the buttons go away.
    refusal = apiError(409, "action_set_not_current");
    view = childView({ status: "playing", action_set: null });
    const before = callsTo(calls, "GET", "/api/child/view").length;
    await user.click(screen.getByTestId("choice-1"));
    await waitFor(() => expect(screen.queryByTestId("action-buttons")).toBeNull());
    expect(callsTo(calls, "GET", "/api/child/view").length).toBe(before + 1);
    expect(screen.queryByTestId("choice-error-1")).toBeNull();
  });

  it("keeps the screen awake while paired and lets go when unpaired", async () => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    const sentinel = { released: false, release: vi.fn(async () => undefined), addEventListener: vi.fn() };
    const request = vi.fn(async () => sentinel);
    vi.stubGlobal("navigator", { ...window.navigator, wakeLock: { request } });
    fakeServer({ "GET /api/child/view": () => json(200, childView()) });
    render(<ChildApp />);
    await screen.findByTestId("seat-header");
    await waitFor(() => expect(request).toHaveBeenCalledWith("screen"));
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerClose(1008);
    });
    expect(await screen.findByTestId("pair-screen")).toBeTruthy();
    await waitFor(() => expect(sentinel.release).toHaveBeenCalledTimes(1));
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

  it.each(["visibilitychange", "online", "pageshow"])("checks the view on %s", async (event) => {
    window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
    let ended = false;
    const calls = fakeServer({
      "GET /api/child/view": () => ended
        ? apiError(401, "auth_invalid")
        : json(200, childView({ status: "playing", action_set: buttons() })),
    });
    render(<ChildApp />);
    await screen.findByTestId("action-buttons");
    ended = true;
    if (event === "visibilitychange") {
      const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
      act(() => document.dispatchEvent(new Event(event)));
      expect(callsTo(calls, "GET", "/api/child/view")).toHaveLength(1);
      visibility.mockReturnValue("visible");
      act(() => document.dispatchEvent(new Event(event)));
      visibility.mockRestore();
    } else {
      act(() => window.dispatchEvent(new Event(event)));
    }
    await screen.findByTestId("pair-screen");
    expect(screen.queryByTestId("action-buttons")).toBeNull();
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
