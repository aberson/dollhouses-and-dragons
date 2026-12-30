// The parent's Setup, Lobby and Play pages driven like a user: the real ParentApp with its real
// request wrapper and WebSocket client; fetch is a small fake backend and WebSocket a fake socket.

import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TOKEN_HEADER, TOKEN_STORAGE_KEY } from "../../shared/api";
import { installFakeWebSocket } from "../../shared/fakeSocket.testutil";
import type { FakeSocket } from "../../shared/fakeSocket.testutil";
import { apiError, callsTo, fakeServer, json } from "../../shared/fakeServer.testutil";
import type { Call, Route } from "../../shared/fakeServer.testutil";
import type { ParentView, Player, SessionOptions } from "../../shared/types";
import ParentApp from "../App";
import { optionsFromForm, DEFAULT_FORM } from "./Setup";

const TOKEN = "T".repeat(43);

function makeView(options: Partial<SessionOptions> = {}, players: Player[] = []): ParentView {
  return {
    campaign: { id: "adventure-1", name: "Adventure 1" },
    session: {
      id: "session-001",
      name: "Session 1",
      options: { whisper: true, players: 2, view_mode: "per-child", picture_interval_s: 60, ...options },
    },
    state: {
      status: "lobby",
      version: players.length,
      players,
      scene: { title: "", detail: "" },
      activity: { title: "", detail: "" },
    },
    suggestions: [],
    story_so_far: "",
    saved_characters: [],
    paired_seats: [],
  };
}

function player(seat: string, label: string, name: string | null = null): Player {
  return {
    seat,
    label,
    character_id: name === null ? null : name.toLowerCase().replace(/\s+/g, "-"),
    name,
    avatar_image_id: null,
  };
}

let sockets: FakeSocket[];

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
  window.sessionStorage.setItem(TOKEN_STORAGE_KEY, TOKEN);
  sockets = installFakeWebSocket(vi.stubGlobal);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function signedInRoutes(extra: Record<string, Route>): Record<string, Route> {
  return { "GET /api/auth/status": () => json(200, { pin_set: true }), ...extra };
}

function bodies(calls: Call[], method: string, url: string): unknown[] {
  return callsTo(calls, method, url).map((c) => c.body);
}

describe("optionsFromForm", () => {
  it("leaves the seed out when every seed field is blank", () => {
    expect(optionsFromForm(DEFAULT_FORM)).toEqual({
      whisper: true,
      players: 2,
      view_mode: "per-child",
      picture_interval_s: 60,
    });
  });

  it("sends only the seed fields that were answered, trimmed", () => {
    const options = optionsFromForm({ ...DEFAULT_FORM, setting: "  castle ", difficulty: "tricky" });
    expect(options.seed).toEqual({ setting: "castle", difficulty: "tricky" });
  });
});

describe("Setup page", () => {
  it("creates a campaign and a session with the setup questions, then moves to the lobby", async () => {
    let view: ParentView | null = null;
    const calls = fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () =>
          view === null ? apiError(404, "no_open_session") : json(200, view),
        "GET /api/campaigns": () => json(200, []),
        "POST /api/campaigns": (call) =>
          json(201, { id: "adventure-1", name: (call.body as { name: string }).name }),
        "POST /api/campaigns/adventure-1/sessions": (call) => {
          const body = call.body as { options: SessionOptions };
          view = makeView(body.options);
          return json(201, { id: "session-001" });
        },
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.type(await screen.findByTestId("new-campaign-input"), "Adventure 1");
    await user.click(screen.getByRole("button", { name: "Create campaign" }));
    await screen.findByText(/Adventure 1 \(0 sessions\)/);

    await user.click(screen.getByTestId("whisper-input")); // off
    const players = screen.getByTestId("players-input");
    await user.clear(players);
    await user.type(players, "3");
    await user.click(screen.getByTestId("view-mode-party"));
    const interval = screen.getByTestId("picture-interval-input");
    await user.clear(interval);
    await user.type(interval, "90");
    await user.type(screen.getByTestId("seed-setting-input"), "castle");
    await user.type(screen.getByTestId("seed-inhabitants-input"), "both");
    await user.selectOptions(screen.getByTestId("seed-difficulty-input"), "gentle");
    await user.type(screen.getByTestId("seed-creature-input"), "a sleepy dragon");
    await user.click(screen.getByTestId("create-session"));

    expect(await screen.findByTestId("lobby-page")).toBeTruthy();
    expect(bodies(calls, "POST", "/api/campaigns/adventure-1/sessions")).toEqual([
      {
        name: "Session 1",
        options: {
          whisper: false,
          players: 3,
          view_mode: "party",
          picture_interval_s: 90,
          seed: {
            setting: "castle",
            inhabitants: "both",
            difficulty: "gentle",
            creature: "a sleepy dragon",
          },
        },
      },
    ]);
    expect(screen.getByTestId("lobby-summary").textContent).toContain("castle");
    expect(screen.getByTestId("lobby-summary").textContent).toContain("one shared screen");
  });

  it("picks an existing campaign and shows the server's refusal of invalid options", async () => {
    const calls = fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () => apiError(404, "no_open_session"),
        "GET /api/campaigns": () =>
          json(200, [
            { id: "adventure-1", name: "Adventure 1", sessions: 1 },
            { id: "adventure-2", name: "Adventure 2", sessions: 0 },
          ]),
        "POST /api/campaigns/adventure-2/sessions": () =>
          apiError(422, "invalid_request", {}, "options.picture_interval_s: must be at least 30"),
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.click(await screen.findByLabelText(/Adventure 2/));
    // The form's own limits stop what it can (players 1-8); the server's word is final.
    expect((screen.getByTestId("players-input") as HTMLInputElement).max).toBe("8");
    const interval = screen.getByTestId("picture-interval-input");
    await user.clear(interval);
    await user.type(interval, "5");
    await user.click(screen.getByTestId("create-session"));
    expect((await screen.findByTestId("setup-error")).textContent).toContain("at least 30");
    expect(bodies(calls, "POST", "/api/campaigns/adventure-2/sessions")).toHaveLength(1);
    expect(screen.getByTestId("setup-page")).toBeTruthy();
  });
});

describe("Lobby page", () => {
  it("adds players, sets a saved character, shows codes and pairing, and starts", async () => {
    let view = makeView();
    view.saved_characters = [
      { character_id: "baron-biscuit", name: "Baron Biscuit", avatar_url: null },
    ];
    const calls = fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () => json(200, view),
        "POST /api/sessions/session-001/players": (call) => {
          const body = call.body as { label: string; character_name?: string };
          const seat = `p${view.state.players.length + 1}`;
          const added = player(seat, body.label, body.character_name ?? null);
          view = { ...view, state: { ...view.state, players: [...view.state.players, added] } };
          return json(201, { seat, version: view.state.players.length });
        },
        "POST /api/sessions/session-001/players/p2/character": () => {
          const players = view.state.players.map((p) =>
            p.seat === "p2" ? { ...p, character_id: "baron-biscuit", name: "Baron Biscuit" } : p,
          );
          view = { ...view, state: { ...view.state, players } };
          return json(200, { version: 9 });
        },
        "POST /api/auth/pairing-codes": () =>
          json(200, { code: "4821", expires_at: "2026-12-29T18:05:00.000Z" }),
        "POST /api/sessions/session-001/start": () => {
          view = { ...view, state: { ...view.state, status: "playing" } };
          return json(200, { version: 10 });
        },
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    expect((await screen.findByTestId("start-session") as HTMLButtonElement).disabled).toBe(true);

    await user.type(screen.getByTestId("player-label-input"), "Child A");
    await user.type(screen.getByTestId("player-character-input"), "Captain Pebble");
    await user.click(screen.getByTestId("add-player"));
    expect((await screen.findByTestId("character-p1")).textContent).toContain("Captain Pebble");
    await user.type(screen.getByTestId("player-label-input"), "Child B");
    await user.click(screen.getByTestId("add-player"));
    await screen.findByTestId("player-card-p2");
    expect(bodies(calls, "POST", "/api/sessions/session-001/players")).toEqual([
      { label: "Child A", character_name: "Captain Pebble" },
      { label: "Child B" },
    ]);
    expect(screen.getByText("Every seat is taken.")).toBeTruthy();

    // Pick the saved character for p2.
    await user.click(screen.getByTestId("pick-p2-baron-biscuit"));
    expect(bodies(calls, "POST", "/api/sessions/session-001/players/p2/character")).toEqual([
      { character_name: "Baron Biscuit" },
    ]);
    await waitFor(() =>
      expect(screen.getByTestId("character-p2").textContent).toContain("Baron Biscuit"),
    );
    // Once held, the saved character is no longer offered.
    expect(screen.queryByTestId("pick-p1-baron-biscuit")).toBeNull();

    // A pairing code per seat, with its expiry.
    await user.click(within(screen.getByTestId("pairing-p1")).getByRole("button"));
    expect((await screen.findByTestId("code-p1")).textContent).toBe("4821");
    expect(screen.getByTestId("code-expiry-p1").textContent).toMatch(/until \d\d:\d\d/);
    expect(bodies(calls, "POST", "/api/auth/pairing-codes")).toEqual([{ seat: "p1" }]);
    expect(screen.getByTestId("pairing-state-p1").textContent).toBe("(not paired)");

    // The device pairs: the session.state signal re-reads the view and the seat shows paired.
    view = { ...view, paired_seats: ["p1"] };
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
      sockets[0]!.triggerMessage({
        topic: "session.state",
        ts: "2026-12-29T18:00:00Z",
        payload: { version: 9 },
        schema_version: 1,
      });
    });
    await waitFor(() =>
      expect(screen.getByTestId("pairing-state-p1").textContent).toBe("(paired)"),
    );
    expect(screen.getByTestId("paired-p1").textContent).toBe("Device paired");
    expect(screen.getByTestId("paired-p2").textContent).toBe("No device yet");

    await user.click(screen.getByTestId("start-session"));
    expect(await screen.findByTestId("play-page")).toBeTruthy();
    expect(callsTo(calls, "POST", "/api/sessions/session-001/start")).toHaveLength(1);
  });

  it("shows a refused character in plain words", async () => {
    const view = makeView({}, [player("p1", "Child A", "Zip"), player("p2", "Child B")]);
    fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () => json(200, view),
        "POST /api/sessions/session-001/players/p2/character": () =>
          apiError(409, "character_taken", {}, "seat p1 already plays Zip"),
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.type(await screen.findByTestId("character-input-p2"), "zip");
    await user.click(within(screen.getByTestId("player-card-p2")).getByRole("button", { name: "Set" }));
    expect((await screen.findByTestId("player-error-p2")).textContent).toContain("already plays");
  });

  it("a party session shows one shared-screen code and no per-seat pairing", async () => {
    const view = makeView({ view_mode: "party" }, [player("p1", "Child A")]);
    const calls = fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () => json(200, view),
        "POST /api/auth/pairing-codes": () =>
          json(200, { code: "1357", expires_at: "2026-12-29T18:05:00.000Z" }),
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    const party = await screen.findByTestId("pairing-party");
    expect(screen.queryByTestId("pairing-p1")).toBeNull();
    expect(screen.queryByTestId("paired-p1")).toBeNull();
    await user.click(within(party).getByRole("button"));
    expect((await screen.findByTestId("code-party")).textContent).toBe("1357");
    expect(bodies(calls, "POST", "/api/auth/pairing-codes")).toEqual([{ seat: "party" }]);
  });
});

describe("pages follow the session state", () => {
  it("after a reload the page matches the session: lobby, then play", async () => {
    let view = makeView({}, [player("p1", "Child A")]);
    fakeServer(signedInRoutes({ "GET /api/sessions/current": () => json(200, view) }));
    render(<ParentApp />);
    expect(await screen.findByTestId("lobby-page")).toBeTruthy();
    cleanup();
    view = { ...view, state: { ...view.state, status: "playing" } };
    render(<ParentApp />);
    expect(await screen.findByTestId("play-page")).toBeTruthy();
  });

  it("re-reads the view after a reconnect", async () => {
    let view: ParentView | null = null;
    const calls = fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () =>
          view === null ? apiError(404, "no_open_session") : json(200, view),
        "GET /api/campaigns": () => json(200, []),
      }),
    );
    render(<ParentApp />);
    await screen.findByTestId("setup-page");
    // A session was opened elsewhere while the socket was down.
    view = makeView();
    act(() => {
      const first = sockets[0]!;
      first.triggerOpen();
      first.triggerMessage({ type: "ready" });
      first.triggerClose(1006);
    });
    // The client reconnects after its backoff; drive the new socket to ready.
    await waitFor(() => expect(sockets.length).toBe(2), { timeout: 3000 });
    act(() => {
      sockets[1]!.triggerOpen();
      sockets[1]!.triggerMessage({ type: "ready" });
    });
    expect(await screen.findByTestId("lobby-page")).toBeTruthy();
    expect(callsTo(calls, "GET", "/api/sessions/current").length).toBeGreaterThanOrEqual(2);
  });

  it("the socket authenticates with the parent token, and a refused token goes back to PIN login", async () => {
    fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () => apiError(404, "no_open_session"),
        "GET /api/campaigns": () => json(200, []),
      }),
    );
    render(<ParentApp />);
    await screen.findByTestId("setup-page");
    act(() => sockets[0]!.triggerOpen());
    expect(JSON.parse(sockets[0]!.sent[0]!)).toEqual({ type: "auth", token: TOKEN });
    expect(sockets[0]!.url).not.toContain(TOKEN);
    act(() => sockets[0]!.triggerClose(1008));
    expect(await screen.findByTestId("pin-login")).toBeTruthy();
    expect(window.sessionStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull();
    // No reconnect after the refusal.
    expect(sockets).toHaveLength(1);
  });

  it("every API call carries the parent token in the header", async () => {
    const calls = fakeServer(
      signedInRoutes({ "GET /api/sessions/current": () => json(200, makeView()) }),
    );
    render(<ParentApp />);
    await screen.findByTestId("lobby-page");
    const authed = calls.filter((c) => c.url !== "/api/auth/status");
    expect(authed.length).toBeGreaterThan(0);
    for (const call of authed) expect(call.headers.get(TOKEN_HEADER)).toBe(TOKEN);
  });
});
