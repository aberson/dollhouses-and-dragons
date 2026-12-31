// The parent's Setup, Lobby and Play pages driven like a user: the real ParentApp with its real
// request wrapper and WebSocket client; fetch is a small fake backend and WebSocket a fake socket.

import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TOKEN_HEADER, TOKEN_STORAGE_KEY } from "../../shared/api";
import { installFakeWebSocket } from "../../shared/fakeSocket.testutil";
import type { FakeSocket } from "../../shared/fakeSocket.testutil";
import { apiError, callsTo, fakeObjectUrls, fakeServer, json, picture } from "../../shared/fakeServer.testutil";
import type { Call, Route } from "../../shared/fakeServer.testutil";
import type { ParentActionSet, ParentView, Player, SessionOptions } from "../../shared/types";
import { MAX_BACKOFF_MS } from "../../shared/wsClient";
import ParentApp from "../App";
import { settings } from "../components/settings.testutil";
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
      npcs: [],
      enemies: [],
      main_image_id: null,
      pending_images: [],
      action_set: null,
      open_jobs: [],
    },
    suggestions: [],
    story_so_far: "",
    saved_characters: [],
    paired_seats: [],
    rounds: [],
    undo_action_set_id: null,
    child_views: {},
    devices: {},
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
  vi.useRealTimers();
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
      picture_interval_s: 300,
    });
  });

  it("sends only the seed fields that were answered, trimmed", () => {
    const options = optionsFromForm({ ...DEFAULT_FORM, setting: "  castle ", difficulty: "tricky" });
    expect(options.seed).toEqual({ setting: "castle", difficulty: "tricky" });
  });
});

it("expires a device code in the open popover without another server signal", async () => {
  const view = makeView({}, [player("p1", "Child A")]);
  view.state.status = "playing";
  view.devices.p1 = { paired: false, connected: false, last_seen: null };
  const expires = Date.now() + 300000;
  const calls = fakeServer(signedInRoutes({
    "GET /api/sessions/current": () => json(200, view),
    "POST /api/auth/pairing-codes": () => json(200, { code: "0235", expires_at: new Date(expires).toISOString() }),
  }));
  render(<ParentApp />);
  await userEvent.click(within(await screen.findByRole("region", { name: "Play controls" })).getByRole("button", { name: "Child A" }));
  const dialog = within(screen.getByRole("dialog", { name: "Child A tablet" }));
  vi.useFakeTimers();
  try {
    await act(async () => dialog.getByRole("button", { name: "New code" }).click());
    expect(dialog.getByText("0235")).toBeTruthy();
    expect(bodies(calls, "POST", "/api/auth/pairing-codes")).toEqual([{ seat: "p1" }]);
    act(() => { vi.setSystemTime(expires); vi.advanceTimersByTime(500); });
    expect(dialog.getByText("Code expired")).toBeTruthy();
    expect(dialog.queryByText("0235")).toBeNull();
    expect(dialog.getByRole("button", { name: "New code" })).toBeTruthy();
  } finally {
    vi.useRealTimers();
  }
});

describe("The suggested question", () => {
  it("holds the visible choices through a refresh and confirms replacement for the selected seat", async () => {
    const current = makeView({}, [player("p1", "Child A"), player("p2", "Child B")]);
    current.state.status = "playing";
    current.state.action_set = { id: "act-8", prompt: "Cross?", choices: ["Swim", "Fly"], for_seat: null, picks: { p1: 0 } };
    current.suggested_set = { prompt: "Find Vemrel?", choices: ["Look up", "Look down"] };
    const show = "/api/sessions/session-001/action-sets";
    const another = "/api/sessions/session-001/suggested-set/another";
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, current),
      ["POST " + show]: () => json(201, { id: "act-9", version: 9 }),
      ["POST " + another]: () => json(200, { version: 8 }),
    }));
    render(<ParentApp />);
    const user = userEvent.setup();
    const box = within(await screen.findByRole("region", { name: "Suggested question" }));
    await user.click(within(screen.getByTestId("action-for-seat")).getByRole("button", { name: "Child B" }));
    await user.click(box.getByRole("button", { name: "Another" }));
    expect(bodies(calls, "POST", another)).toEqual([{}]);
    expect(box.getByText("Find Vemrel?")).toBeTruthy();
    current.suggested_set = { prompt: "Find Tivra?", choices: ["Hop", "Run"] };
    act(() => {
      sockets[0].triggerOpen();
      sockets[0].triggerMessage({ type: "ready" });
      sockets[0].triggerMessage({ topic: "suggestions", ts: "now", payload: { visible: [] }, schema_version: 1 });
    });
    await box.findByText("Newer suggestion ready");
    expect(box.queryByText("Find Tivra?")).toBeNull();
    await user.click(box.getByRole("button", { name: "Show buttons" }));
    expect(bodies(calls, "POST", show)).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Replace anyway" }));
    expect(bodies(calls, "POST", show)).toEqual([{
      prompt: "Find Vemrel?", choices: ["Look up", "Look down"], for_seat: "p2",
      seen_action_set_id: "act-8", seen_picks: 1,
    }]);
    await user.click(box.getByRole("button", { name: "Change first" }));
    expect((screen.getByTestId("action-prompt-input") as HTMLInputElement).value).toBe("Find Tivra?");
    expect((screen.getByTestId("action-choice-1") as HTMLInputElement).value).toBe("Run");
    expect(bodies(calls, "POST", show)).toHaveLength(1);
  });
});

describe("Setup page", () => {
  it("numbers the next session until the parent types a name", async () => {
    fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => apiError(404, "no_open_session"),
      "GET /api/campaigns": () => json(200, [
        { id: "zulven", name: "Zulven", sessions: 2 },
        { id: "mavora", name: "Mavora", sessions: 0 },
      ]),
    }));
    const user = userEvent.setup();
    render(<ParentApp />);
    const earlier = await screen.findByRole("radio", { name: "Zulven 2 sessions" });
    const fresh = screen.getByRole("radio", { name: "Mavora 0 sessions" });
    const input = screen.getByTestId("session-name-input") as HTMLInputElement;
    await user.click(earlier);
    expect(input.value).toBe("Session 3");
    await user.click(fresh);
    expect(input.value).toBe("Session 1");
    await user.clear(input);
    await user.type(input, "The Zinvrel");
    await user.click(earlier);
    expect(input.value).toBe("The Zinvrel");
  });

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
    await screen.findByRole("radio", { name: "Adventure 1 0 sessions" });
    await user.click(screen.getByText("More options"));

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
    expect(screen.getByTestId("pairing-state-p1").textContent).toBe("Not connected");

    // The device pairs: the session.state signal re-reads the view and the seat shows paired.
    view = { ...view, paired_seats: ["p1"], devices: { p1: { paired: true, connected: true, last_seen: null } } };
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
      expect(screen.getByTestId("pairing-state-p1").textContent).toBe("Connected"),
    );
    expect(screen.getByTestId("paired-p1").textContent).toBe("Device paired");
    expect(screen.getByTestId("paired-p2").textContent).toBe("No device paired");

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
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() => expect(callsTo(calls, "GET", "/api/sessions/current")).toHaveLength(2));
    // The socket drops; a session is opened elsewhere while it is down.
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    act(() => sockets[0]!.triggerClose(1006));
    view = makeView();
    expect(sockets).toHaveLength(1);
    // The client reconnects after its backoff (fake timers: no real waiting).
    act(() => {
      vi.advanceTimersByTime(MAX_BACKOFF_MS);
    });
    expect(sockets).toHaveLength(2);
    vi.useRealTimers();
    expect(screen.getByTestId("setup-page")).toBeTruthy();
    act(() => {
      sockets[1]!.triggerOpen();
      sockets[1]!.triggerMessage({ type: "ready" });
    });
    expect(await screen.findByTestId("lobby-page")).toBeTruthy();
    expect(callsTo(calls, "GET", "/api/sessions/current")).toHaveLength(3);
  });

  it("re-reads the view when the socket is first accepted, so an early change is not missed", async () => {
    let view: ParentView | null = null;
    fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () =>
          view === null ? apiError(404, "no_open_session") : json(200, view),
        "GET /api/campaigns": () => json(200, []),
      }),
    );
    render(<ParentApp />);
    await screen.findByTestId("setup-page");
    // A session opens after the first fetch but before the socket is ready.
    view = makeView();
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    expect(await screen.findByTestId("lobby-page")).toBeTruthy();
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

// --- Play page -------------------------------------------------------------------------------

function playingView(actionSet: ParentActionSet | null = null): ParentView {
  const view = makeView(
    { seed: { setting: "castle", difficulty: "gentle", creature: "a sleepy dragon" } },
    [player("p1", "Child A", "Captain Pebble"), player("p2", "Child B", "Lady Fizz")],
  );
  return { ...view, state: { ...view.state, status: "playing", action_set: actionSet } };
}

describe("Play page", () => {
  it("mirrors each tablet, names the approved picture and preserves Story drafts", async () => {
    const view = playingView({
      id: "act-1", prompt: "Which way?", choices: ["Up", "Down"], picks: { p1: 1 }, for_seat: "p1",
    });
    view.state.scene.title = "Mavora";
    view.state.activity.title = "Cross the water";
    view.state.encounter = { order: [{ kind: "seat", id: "p1" }], index: 0 };
    const image = "img-aaaaaaaaaaaa.jpg";
    const url = "/api/files/adventure-1/shelf/" + image;
    view.state.main_image_id = image;
    for (const p of view.state.players) {
      view.child_views[p.seat] = {
        status: "playing", version: 7, view_mode: "per-child",
        me: { seat: p.seat, name: p.name, avatar_url: null }, party: [],
        scene_title: "Mavora", main_image_url: url,
        action_set: p.seat === "p1" ? {
          id: "act-1", prompt: "Which way?", choices: ["Up", "Down"], my_pick: 1, quick: false,
        } : null,
        turn: { current_name: "Captain Pebble", mine: p.seat === "p1" },
      };
    }
    view.devices.p1 = { paired: true, connected: true, last_seen: null };
    view.devices.p2 = { paired: true, connected: false, last_seen: null };
    const urls = fakeObjectUrls();
    try {
      fakeServer(signedInRoutes({
        "GET /api/sessions/current": () => json(200, view),
        "GET /api/campaigns/adventure-1/shelf": () => json(200, [
          { shelf_id: image, title: "Zulven", url, created_at: "2026-01-01T00:00:00Z" },
        ]),
        ["GET " + url]: () => picture(),
      }));
      render(<ParentApp />);
      const now = within(await screen.findByRole("region", { name: "Now" }));
      expect(await now.findByText("Picture is still Zulven")).toBeTruthy();
      expect(now.getByText("Mavora", { selector: "strong" })).toBeTruthy();
      expect(now.getByText("Cross the water")).toBeTruthy();
      expect(now.getByTestId("use-choice-1").parentElement?.querySelector('[title="Child A (Captain Pebble)"]')).toBeTruthy();
      expect(now.getByTestId("use-choice-0").parentElement?.querySelector('[title="Child A (Captain Pebble)"]')).toBeNull();
      const first = within(now.getByRole("region", { name: "Tablet p1" }));
      const second = within(now.getByRole("region", { name: "Tablet p2" }));
      expect(first.queryByText("Not connected")).toBeNull();
      expect(second.getByText("Not connected")).toBeTruthy();
      expect(first.getByText("Which way?")).toBeTruthy();
      expect(first.getByText("Down").dataset.picked).toBe("true");
      expect(first.getByText("Up").dataset.picked).toBe("false");
      expect(first.getByText("Mavora")).toBeTruthy();
      expect(second.getByText("Mavora")).toBeTruthy();
      expect(first.getByText("Your turn")).toBeTruthy();
      expect(second.queryByText("Which way?")).toBeNull();
      expect(second.getByText("Captain Pebble's turn")).toBeTruthy();
      expect(now.getByRole("heading", { name: "Turn" }).parentElement?.querySelector("b")?.textContent).toBe("Captain Pebble");
      await userEvent.clear(screen.getByTestId("scene-title-input"));
      await userEvent.type(screen.getByTestId("scene-title-input"), "Venzil");
      await userEvent.click(screen.getByRole("tab", { name: "Turn order" }));
      expect(screen.queryByRole("tabpanel", { name: "Story" })).toBeNull();
      await userEvent.click(screen.getByRole("tab", { name: "What I heard" }));
      expect(screen.getByRole("tabpanel", { name: "What I heard" })).toBeTruthy();
      await userEvent.click(screen.getByRole("tab", { name: "Story" }));
      expect(screen.getByTestId<HTMLInputElement>("scene-title-input").value).toBe("Venzil");
    } finally {
      cleanup();
      urls.restore();
    }
  });

  it.each(["typed", "preset", "again", "idea"])("protects existing picks on the %s path", async path => {
    const view = playingView({
      id: "act-1", prompt: "Cross?", choices: ["Jump", "Climb"], picks: { p2: 0 }, for_seat: null,
    });
    view.rounds = [{ id: "act-0", prompt: "Cross?", choices: ["Jump", "Climb"], for_seat: null,
      picks: {}, result: "resolved", outcome: "Jump" }];
    view.suggestions = [{ id: "sug-1", kind: "action_set", title: "Float?", detail: "",
      choices: ["Swim", "Fly"], expires_at: "2099-01-01T00:00:00Z" }];
    const actions = "/api/sessions/session-001/action-sets";
    const approve = "/api/sessions/session-001/suggestions/sug-1/approve";
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      ["POST " + actions]: () => json(201, { id: "act-2", version: 2 }),
      ["POST " + approve]: () => json(200, { version: 2 }),
    }));
    render(<ParentApp />);
    const editor = within(await screen.findByTestId("action-set-editor"));
    expect(editor.queryByRole("checkbox")).toBeNull();
    await userEvent.type(editor.getByLabelText("Choice 1"), "Hop");
    await userEvent.type(editor.getByLabelText("Choice 2"), "Hum");
    await userEvent.click(within(editor.getByLabelText("For")).getByText("Lady Fizz"));
    const show = path === "typed" ? editor.getByTestId("show-action-set")
      : path === "preset" ? editor.getByText("Yes / No")
      : path === "again" ? editor.getByText("Again: Cross?")
      : within(screen.getByRole("article", { name: "Float?" })).getByText("Show buttons");
    await userEvent.click(show);
    const dialog = within(screen.getByRole("alertdialog"));
    expect(dialog.getByText(/Child B already picked/)).toBeTruthy();
    expect(calls.filter(c => c.method === "POST")).toHaveLength(0);
    await userEvent.click(dialog.getByText("Keep the current buttons"));
    expect(editor.getByLabelText<HTMLInputElement>("Choice 1").value).toBe("Hop");
    await userEvent.click(show);
    await userEvent.click(screen.getByText("Replace anyway"));
    if (path === "idea") expect(bodies(calls, "POST", approve)).toEqual([{ seen_action_set_id: "act-1", seen_picks: 1, for_seat: "p2" }]);
    else {
      const expected = path === "typed" ? { prompt: "What do you do?", choices: ["Hop", "Hum"] }
        : path === "preset" ? { prompt: "Yes or no?", choices: ["Yes", "No"] }
        : { prompt: "Cross?", choices: ["Jump", "Climb"] };
      expect(bodies(calls, "POST", actions)).toEqual([{ ...expected, seen_action_set_id: "act-1", seen_picks: 1, for_seat: "p2" }]);
    }
  });

  it("resolves a choice in one press and keeps recent rounds after reopening Play", async () => {
    const shown = { id: "act-1", prompt: "Float?", choices: ["Swim", "Fly"], picks: { p1: 1 }, for_seat: "p1" };
    const view = playingView(shown);
    view.state.encounter = { index: 0, order: [{ kind: "seat", id: "p1" }, { kind: "seat", id: "p2" }] };
    view.rounds = [{ ...shown, id: "act-0", prompt: "Cross?", result: "taken_down", outcome: "" }];
    const url = "/api/sessions/session-001/action-sets/act-1/resolve";
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      ["POST " + url]: () => {
        view.rounds.unshift({ ...shown, result: "resolved", outcome: "Fly", choice_index: 1, advanced: true });
        view.state.action_set = null;
        view.state.encounter!.index = 1;
        return json(200, { version: 9 });
      },
    }));
    const page = render(<ParentApp />);
    await userEvent.click(await screen.findByTestId("use-choice-1"));
    expect(bodies(calls, "POST", url)).toEqual([{ choice_index: 1 }]);
    expect(await screen.findByText("Now it is Lady Fizz's turn.")).toBeTruthy();
    await userEvent.click(screen.getByRole("tab", { name: "Turn order" }));
    expect(screen.getByRole("button", { name: "Next: Captain Pebble" })).toBeTruthy();
    page.unmount();
    render(<ParentApp />);
    expect(await screen.findByText("Again: Float?")).toBeTruthy();
    expect(screen.getByText("Again: Cross?")).toBeTruthy();
  });

  it("offers Undo for a resolved round and drops it after a new set is shown", async () => {
    const view = playingView();
    view.undo_action_set_id = "act-1";
    view.rounds = [{ id: "act-1", prompt: "Where?", choices: ["Up", "Down"], picks: {},
      for_seat: null, result: "resolved", outcome: "Up" }];
    const url = "/api/sessions/session-001/action-sets/act-1/reopen";
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      ["POST " + url]: () => {
        view.undo_action_set_id = null;
        view.state.action_set = { ...view.rounds[0]!, id: "act-3" };
        return apiError(409, "cannot_reopen");
      },
    }));
    render(<ParentApp />);
    await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Undo" })).toBeNull());
    expect(bodies(calls, "POST", url)).toEqual([{}]);
  });

  it("confirms again when a pick arrives before the server writes", async () => {
    const view = playingView({
      id: "act-1", prompt: "Go?", choices: ["Hop", "Hum"], for_seat: null, picks: {},
    });
    const actions = "/api/sessions/session-001/action-sets";
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      ["POST " + actions]: () => {
        if (!Object.keys(view.state.action_set!.picks).length) {
          view.state.action_set!.picks = { p1: 0 };
          return apiError(409, "picks_changed");
        }
        return json(201, { id: "act-2", version: 2 });
      },
    }));
    render(<ParentApp />);
    await userEvent.click(await screen.findByText("Yes / No"));
    const dialog = within(await screen.findByRole("alertdialog"));
    expect(dialog.getByText(/Child A already picked/)).toBeTruthy();
    expect(screen.queryByTestId("action-set-error")).toBeNull();
    await userEvent.click(dialog.getByText("Replace anyway"));
    expect(bodies(calls, "POST", actions)).toEqual([
      { seen_action_set_id: "act-1", seen_picks: 0, prompt: "Yes or no?", choices: ["Yes", "No"] },
      { seen_action_set_id: "act-1", seen_picks: 1, prompt: "Yes or no?", choices: ["Yes", "No"] },
    ]);
  });

  it("loads ideas into drafts, protects typed choices, and sends only the edited draft", async () => {
    const view = playingView();
    view.state.scene.title = "Mavora";
    for (const p of view.state.players) {
      view.child_views[p.seat] = { status: "playing", version: 1, view_mode: "per-child",
        me: { seat: p.seat, name: p.name, avatar_url: null }, party: [],
        scene_title: "Mavora", main_image_url: null, action_set: null, turn: null };
    }
    view.suggestions = [
      { id: "sug-1", kind: "scene", title: "Rilvor", detail: "A hidden pond.", expires_at: "2099-01-01T00:00:00Z" },
      { id: "sug-2", kind: "action_set", title: "Go?", detail: "", choices: ["Hop", "Hum"], expires_at: "2099-01-01T00:00:00Z" },
    ];
    const base = "/api/sessions/session-001";
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      ["POST " + base + "/state"]: () => json(200, { version: 9 }),
      ["POST " + base + "/action-sets"]: () => json(201, { id: "act-2", version: 10 }),
    }));
    render(<ParentApp />);
    const articles = await screen.findAllByRole("article");
    expect(articles.map(card => card.getAttribute("aria-label"))).toEqual(["Go?", "Rilvor"]);
    await userEvent.click(within(articles[1]).getByText("Change first"));
    expect(screen.getByLabelText<HTMLInputElement>("Scene title").value).toBe("Rilvor");
    const now = within(screen.getByTestId("now-bar"));
    expect(now.getByText("Mavora", { selector: "strong" })).toBeTruthy();
    for (const seat of ["p1", "p2"]) {
      const mirror = within(now.getByRole("region", { name: "Tablet " + seat }));
      expect(mirror.getByText("Mavora")).toBeTruthy();
      expect(mirror.queryByText("Rilvor")).toBeNull();
    }
    expect(calls.filter(c => c.method === "POST")).toHaveLength(0);
    await userEvent.type(screen.getByLabelText("Scene title"), " glen");
    await userEvent.click(screen.getByTestId("set-scene"));
    expect(bodies(calls, "POST", base + "/state")).toEqual([
      { op: "set_scene", title: "Rilvor glen", detail: "A hidden pond." },
    ]);
    const change = within(articles[0]).getByText("Change first");
    await userEvent.type(screen.getByLabelText("Choice 1"), "Stay");
    await userEvent.click(change);
    expect(within(articles[0]).getByRole("alert").textContent).toMatch(/already typed/);
    expect(screen.getByLabelText<HTMLInputElement>("Choice 1").value).toBe("Stay");
    await userEvent.clear(screen.getByLabelText("Choice 1"));
    await userEvent.click(change);
    expect(screen.getByLabelText<HTMLInputElement>("Question").value).toBe("Go?");
    expect(bodies(calls, "POST", base + "/action-sets")).toEqual([]);
    await userEvent.click(screen.getByTestId("show-action-set"));
    expect(bodies(calls, "POST", base + "/action-sets")).toEqual([
      { prompt: "Go?", choices: ["Hop", "Hum"], seen_action_set_id: null, seen_picks: 0 },
    ]);
  });

  it("writes all three pace settings together for each preset", async () => {
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, playingView()),
      "GET /api/settings": () => json(200, settings()),
      "PUT /api/settings": call => json(200, { values: call.body }),
    }));
    render(<ParentApp />);
    const ideas = within(await screen.findByRole("group", { name: "Ideas" }));
    for (const label of ["Off", "Calm", "Normal", "Busy"]) await userEvent.click(ideas.getByText(label));
    expect(bodies(calls, "PUT", "/api/settings")).toEqual([
      { suggest_interval_s: 60, drip_interval_s: 15, suggestions_paused: true },
      { suggest_interval_s: 180, drip_interval_s: 45, suggestions_paused: false },
      { suggest_interval_s: 60, drip_interval_s: 15, suggestions_paused: false },
      { suggest_interval_s: 30, drip_interval_s: 5, suggestions_paused: false },
    ]);
  });

  it("refuses an empty question", async () => {
    const calls = fakeServer(signedInRoutes({ "GET /api/sessions/current": () => json(200, playingView()) }));
    render(<ParentApp />);
    const editor = within(await screen.findByTestId("action-set-editor"));
    await userEvent.clear(editor.getByLabelText("Question"));
    await userEvent.type(editor.getByLabelText("Choice 1"), "Hum");
    await userEvent.type(editor.getByLabelText("Choice 2"), "Hop");
    await userEvent.click(editor.getByTestId("show-action-set"));
    expect(editor.getByRole("alert").textContent).toBe("Enter a question first.");
    expect(calls.filter(c => c.method === "POST")).toHaveLength(0);
  });

  it("saves a single picture rule immediately and restores the confirmed switch on refusal", async () => {
    const snapshot = settings();
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, playingView()),
      "GET /api/settings": () => json(200, snapshot),
      "PUT /api/settings": call => {
        if (snapshot.values.picture_rule_kind_creatures === false)
          return apiError(422, "refused", {}, "Rule change refused");
        Object.assign(snapshot.values, call.body);
        return json(200, { values: snapshot.values });
      },
    }));
    render(<ParentApp />);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    const group = within(await screen.findByRole("group", { name: "Picture style" }));
    const switches = group.getAllByRole<HTMLInputElement>("checkbox");
    expect(switches).toEqual(["Gentle scenes only.", "Kind creatures only.", "Leave lettering out."]
      .map(name => group.getByRole("checkbox", { name })));
    expect(switches.map(input => input.checked)).toEqual([true, true, true]);
    await userEvent.click(switches[1]);
    await group.findByText("Picture rule saved.");
    expect(switches.map(input => input.checked)).toEqual([true, false, true]);
    await userEvent.click(switches[1]);
    await screen.findByText(/Rule change refused/);
    expect(switches.map(input => input.checked)).toEqual([true, false, true]);
    expect(bodies(calls, "PUT", "/api/settings")).toEqual([
      { picture_rule_kind_creatures: false }, { picture_rule_kind_creatures: true },
    ]);
  });

  it("saves picture style independently and preserves a refused draft", async () => {
    const snapshot = settings();
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, playingView()),
      "GET /api/settings": () => json(200, snapshot),
      "PUT /api/settings": call => {
        const { picture_style } = call.body as { picture_style: string };
        if (picture_style === "Refused") return apiError(422, "out_of_range", {}, "Style exceeds its limit");
        snapshot.values.picture_style = picture_style;
        return json(200, { values: snapshot.values });
      },
    }));
    render(<ParentApp />);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    const style = await screen.findByRole<HTMLTextAreaElement>("textbox", { name: "Picture style" });
    expect(style.value).toBe("Soft watercolor");
    await userEvent.clear(style);
    await userEvent.type(style, "Gouache");
    expect(screen.getByText("7 / 400 characters")).toBeTruthy();
    await userEvent.click(screen.getByText("Save style"));
    await screen.findByText("Picture style saved.");
    expect(style.value).toBe("Gouache");
    await userEvent.click(screen.getByText("Use the built-in style"));
    await waitFor(() => expect(style.value).toBe("Soft watercolor"));
    await userEvent.clear(style);
    await userEvent.type(style, "Refused");
    await userEvent.click(screen.getByText("Save style"));
    await screen.findByText(/Style exceeds its limit/);
    expect(style.value).toBe("Refused");
    expect(bodies(calls, "PUT", "/api/settings")).toEqual([
      { picture_style: "Gouache" }, { picture_style: "" }, { picture_style: "Refused" },
    ]);
  });

  it("keeps the microphone off when listening was not enabled for this session", async () => {
    const view = playingView();
    view.session.options.whisper = false;
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      "GET /api/settings": () => json(200, settings()),
    }));
    render(<ParentApp />);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    await screen.findByRole("button", { name: "Save settings" });
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Microphone off" }).disabled).toBe(true);
    expect(calls.filter((call) => call.url.endsWith("/transcript"))).toHaveLength(0);
  });

  it.each([
    ["Listening", false, "Listening"],
    ["Not listening", true, "Microphone paused"],
    ["Not listening. Check microphone and models.", false, "Microphone not working"],
  ] as const)("shows confirmed microphone and tray status on a busy page: %s", async (status, paused, label) => {
    const view = playingView({
      id: "act-1", prompt: "Choose", choices: ["Go", "Wait"], picks: { p1: 0 }, for_seat: null,
    });
    view.state.encounter = { order: [{ kind: "seat", id: "p1" }], index: 0 };
    view.state.pending_images = [{ image_id: "img-0123456789ab.jpg", purpose: "scene", seat: null }];
    view.state.open_jobs = ["job-2"];
    view.suggestions = ["Zulven", "Mavora"].map((title, i) => ({
      id: "sug-" + (i + 1), kind: "scene", title, detail: "", expires_at: "2099-01-01T00:00:00Z",
    }));
    fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      "GET /api/settings": () => json(200, { values: { mic_paused: paused } }),
      "GET /api/sessions/session-001/transcript": () => json(200, { status, lines: [] }),
    }));
    render(<ParentApp />);
    const controls = within(await screen.findByRole("region", { name: "Play controls" }));
    expect(await controls.findByRole("button", { name: label })).toBeTruthy();
    expect(screen.getByRole("region", { name: "Play controls" }).textContent).not.toContain("?");
    expect(controls.getByText("4 waiting")).toBeTruthy();
  });

  it("shows the seed, sets the scene and activity and adds and removes NPCs and enemies", async () => {
    let view = playingView();
    const calls = fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () => json(200, view),
        "POST /api/sessions/session-001/state": (call) => {
          const body = call.body as { op: string; title?: string; name?: string; detail?: string };
          const state = { ...view.state };
          if (body.op === "set_scene") state.scene = { title: body.title!, detail: body.detail ?? "" };
          if (body.op === "set_activity")
            state.activity = { title: body.title!, detail: body.detail ?? "" };
          if (body.op === "add_npc")
            state.npcs = [...state.npcs, { name: body.name!, detail: body.detail ?? "" }];
          if (body.op === "add_enemy")
            state.enemies = [...state.enemies, { name: body.name!, detail: body.detail ?? "" }];
          if (body.op === "remove_npc") state.npcs = state.npcs.filter((n) => n.name !== body.name);
          view = { ...view, state };
          return json(200, { version: 20 });
        },
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    const seed = await screen.findByTestId("play-seed");
    expect(within(seed).getByTestId("seed-setting").textContent).toBe("castle");
    expect(within(seed).getByTestId("seed-creature").textContent).toBe("a sleepy dragon");
    expect(within(seed).getByTestId("seed-difficulty").textContent).toBe("gentle");
    expect(screen.getByTestId<HTMLInputElement>("scene-title-input").value).toBe("");

    await user.type(screen.getByTestId("scene-title-input"), "Mossy Glade");
    await user.click(screen.getAllByText("Private note")[0]);
    await user.type(screen.getByTestId("scene-detail-input"), "Soft green light");
    await user.click(screen.getByTestId("set-scene"));
    await waitFor(() =>
      expect(screen.queryByText("Not on the screens yet")).toBeNull(),
    );
    expect((screen.getByTestId("scene-title-input") as HTMLInputElement).value).toBe("Mossy Glade");

    await user.type(screen.getByTestId("activity-title-input"), "Find the key");
    await user.click(screen.getByTestId("set-activity"));
    await user.click(screen.getByRole("button", { name: "+ Add" }));
    await user.type(screen.getByTestId("npc-name-input"), "Old Teapot");
    await user.type(screen.getByTestId("npc-detail-input"), "Hums when happy");
    await user.click(screen.getByTestId("add-npc"));
    await user.click(await screen.findByRole("button", { name: "+ Add" }));
    await user.selectOptions(screen.getByLabelText("Who to add"), "enemy");
    await user.type(screen.getByTestId("enemy-name-input"), "Sock Goblin");
    await user.click(screen.getByTestId("add-enemy"));
    expect((await screen.findByTestId("npc-0")).textContent).toContain("Old Teapot");
    expect((await screen.findByTestId("enemy-0")).textContent).toContain("Sock Goblin");
    await user.click(screen.getByTestId("remove-npc-0"));
    await waitFor(() => expect(screen.queryByTestId("npc-0")).toBeNull());

    expect(bodies(calls, "POST", "/api/sessions/session-001/state")).toEqual([
      { op: "set_scene", title: "Mossy Glade", detail: "Soft green light" },
      { op: "set_activity", title: "Find the key" },
      { op: "add_npc", name: "Old Teapot", detail: "Hums when happy" },
      { op: "add_enemy", name: "Sock Goblin" },
      { op: "remove_npc", name: "Old Teapot" },
    ]);
  });

  it("shows the server's refusal of a state change", async () => {
    fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () => json(200, playingView()),
        "POST /api/sessions/session-001/state": () =>
          apiError(409, "cast_name_taken", {}, "an enemy called Sock Goblin is already in the scene"),
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.click(await screen.findByRole("button", { name: "+ Add" }));
    await user.selectOptions(screen.getByLabelText("Who to add"), "enemy");
    await user.type(await screen.findByTestId("enemy-name-input"), "sock goblin");
    await user.click(screen.getByTestId("add-enemy"));
    expect((await screen.findByTestId("state-error")).textContent).toContain("already in the scene");
    expect((screen.getByTestId("enemy-name-input") as HTMLInputElement).value).toBe("sock goblin");
  });

  it("shows action buttons to everyone or to one seat, lists picks by seat and resolves", async () => {
    let view = playingView();
    const calls = fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () => json(200, view),
        "POST /api/sessions/session-001/action-sets": (call) => {
          const body = call.body as { prompt: string; choices: string[]; for_seat?: string };
          const actionSet: ParentActionSet = {
            id: "act-21",
            prompt: body.prompt,
            choices: body.choices,
            for_seat: body.for_seat ?? null,
            picks: {},
          };
          view = { ...view, state: { ...view.state, action_set: actionSet } };
          return json(201, { id: "act-21", version: 21 });
        },
        "POST /api/sessions/session-001/action-sets/act-21/resolve": () => {
          view = { ...view, state: { ...view.state, action_set: null } };
          return json(200, { version: 24 });
        },
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    expect((await screen.findByTestId("no-action-set")).textContent).toBe("No buttons on screen.");
    const show = screen.getByTestId("show-action-set") as HTMLButtonElement;
    await user.clear(screen.getByTestId("action-prompt-input"));
    await user.type(screen.getByTestId("action-prompt-input"), "Which way?");
    await user.type(screen.getByTestId("action-choice-0"), "Left");
    expect(show.disabled).toBe(true); // two choices are needed
    await user.type(screen.getByTestId("action-choice-2"), "Up the tree");
    expect(show.disabled).toBe(false);
    await user.click(show);
    expect(await screen.findByTestId("on-screen-prompt")).toBeTruthy();
    expect(screen.getByTestId("on-screen-for").textContent).toBe("for everyone");
    expect(screen.getByTestId("pick-p1").textContent).toBe("Child A (Captain Pebble): no pick yet");
    expect(screen.getByTestId("pick-p2").textContent).toBe("Child B (Lady Fizz): no pick yet");

    // Both children pick: the session.state signal re-reads the view.
    view = {
      ...view,
      state: { ...view.state, action_set: { ...view.state.action_set!, picks: { p1: 0, p2: 1 } } },
    };
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() =>
      expect(screen.getByTestId("pick-p1").textContent).toBe("Child A (Captain Pebble): Left"),
    );
    expect(screen.getByTestId("pick-p2").textContent).toBe("Child B (Lady Fizz): Up the tree");

    // Resolve with an outcome (a choice can fill it in).
    const resolve = screen.getByTestId("resolve-action-set") as HTMLButtonElement;
    expect(resolve.disabled).toBe(true);
    await user.click(screen.getByText("Write an outcome"));
    await user.type(screen.getByTestId("outcome-input"), "Up the tree, and they see the sea");
    await user.click(resolve);
    expect(await screen.findByTestId("no-action-set")).toBeTruthy();

    // A set for one seat.
    await user.type(screen.getByTestId("action-choice-0"), "Hop");
    await user.type(screen.getByTestId("action-choice-1"), "Skip");
    await user.click(within(screen.getByTestId("action-for-seat")).getByRole("button", { name: "Lady Fizz" }));
    await user.click(screen.getByTestId("show-action-set"));
    await waitFor(() =>
      expect(screen.getByTestId("on-screen-for").textContent).toBe("for Child B (Lady Fizz)"),
    );
    expect(screen.queryByTestId("pick-p1")).toBeNull();
    expect(screen.getByTestId("pick-p2")).toBeTruthy();

    expect(bodies(calls, "POST", "/api/sessions/session-001/action-sets")).toEqual([
      { seen_action_set_id: null, seen_picks: 0, prompt: "Which way?", choices: ["Left", "Up the tree"] },
      { seen_action_set_id: null, seen_picks: 0, prompt: "What do you do?", choices: ["Hop", "Skip"], for_seat: "p2" },
    ]);
    expect(bodies(calls, "POST", "/api/sessions/session-001/action-sets/act-21/resolve")).toEqual([
      { outcome: "Up the tree, and they see the sea" },
    ]);
  });

  it("an outcome typed for one set is cleared when the set is replaced", async () => {
    const first: ParentActionSet = {
      id: "act-21",
      prompt: "Which way?",
      choices: ["Left", "Right"],
      for_seat: null,
      picks: {},
    };
    let view = playingView(first);
    fakeServer(signedInRoutes({ "GET /api/sessions/current": () => json(200, view) }));
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.click(await screen.findByText("Write an outcome"));
    await user.type(await screen.findByTestId("outcome-input"), "They go left");
    view = playingView({ ...first, id: "act-25", prompt: "Now what?" });
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() =>
      expect(screen.getByTestId("on-screen-prompt").textContent).toContain("Now what?"),
    );
    expect((screen.getByTestId("outcome-input") as HTMLInputElement).value).toBe("");
  });

  it("a failed refresh keeps the page and what was typed, and says so", async () => {
    let failing = false;
    fakeServer(
      signedInRoutes({
        "GET /api/sessions/current": () =>
          failing ? apiError(500, "internal_error", {}, "server hiccup") : json(200, playingView()),
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.clear(await screen.findByTestId("action-prompt-input"));
    await user.type(screen.getByTestId("action-prompt-input"), "Which way?");
    failing = true;
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    expect((await screen.findByTestId("session-refresh-error")).textContent).toContain(
      "server hiccup",
    );
    expect(screen.getByTestId("play-page")).toBeTruthy();
    expect((screen.getByTestId("action-prompt-input") as HTMLInputElement).value).toBe(
      "Which way?",
    );
    expect(screen.queryByTestId("session-error")).toBeNull();
    // The next signal succeeds: the error goes away.
    failing = false;
    act(() =>
      sockets[0]!.triggerMessage({
        topic: "session.state",
        ts: "2026-12-29T18:00:00Z",
        payload: { version: 30 },
        schema_version: 1,
      }),
    );
    await waitFor(() => expect(screen.queryByTestId("session-refresh-error")).toBeNull());
    expect((screen.getByTestId("action-prompt-input") as HTMLInputElement).value).toBe(
      "Which way?",
    );
  });

  it("on a party session the shared screen's pick is listed", async () => {
    const view = playingView({
      id: "act-30",
      prompt: "Go?",
      choices: ["Yes", "No"],
      for_seat: null,
      picks: { party: 1 },
    });
    view.session.options = { ...view.session.options, view_mode: "party" };
    fakeServer(signedInRoutes({ "GET /api/sessions/current": () => json(200, view) }));
    render(<ParentApp />);
    expect((await screen.findByTestId("pick-party")).textContent).toBe("Shared screen: No");
    expect(screen.queryByTestId("pick-p1")).toBeNull();
  });
});


describe("Parent suggestion workflow", () => {
  it("shows the released card on the suggestions signal and approves it from Play", async () => {
    const current = playingView();
    current.suggestions = [{
      id: "sug-9", kind: "character", title: "Old lobby card", seat: "p1",
      detail: "A seat name.", expires_at: new Date(Date.now() + 120000).toISOString(),
    }];
    const path = "/api/sessions/session-001/suggestions/sug-12/approve";
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, current),
      ["POST " + path]: () => {
        current.suggestions = [];
        return json(200, { version: 14 });
      },
    }));
    render(<ParentApp />);
    await screen.findByTestId("play-page");
    expect(screen.queryByText("Old lobby card")).toBeNull();
    act(() => {
      sockets[0]!.triggerOpen();
      sockets[0]!.triggerMessage({ type: "ready" });
    });
    await waitFor(() => expect(callsTo(calls, "GET", "/api/sessions/current").length).toBeGreaterThan(1));
    current.suggestions = [{ id: "sug-12", kind: "scene", title: "Rimpli hill",
      detail: "The glowberries hum.", expires_at: new Date(Date.now() + 120000).toISOString() }];
    act(() => sockets[0]!.triggerMessage({ topic: "suggestions", schema_version: 1,
      ts: new Date().toISOString(), payload: { visible: current.suggestions } }));
    await userEvent.click(await screen.findByRole("button", { name: "Use" }));
    expect(bodies(calls, "POST", path)).toEqual([{}]);
    expect(screen.queryByRole("article", { name: "Rimpli hill" })).toBeNull();
  });

  it("puts a character suggestion on its seat in the lobby", async () => {
    const current = makeView({}, [player("p1", "Child A"), player("p2", "Child B")]);
    current.suggestions = [{ id: "sug-8", kind: "character", title: "Zimbrel", seat: "p2",
      detail: "A tinkerer.", expires_at: new Date(Date.now() + 120000).toISOString() }];
    fakeServer(signedInRoutes({ "GET /api/sessions/current": () => json(200, current) }));
    render(<ParentApp />);
    const first = await screen.findByTestId("player-card-p1");
    const second = screen.getByTestId("player-card-p2");
    expect(within(first).queryByRole("button", { name: "Approve Zimbrel" })).toBeNull();
    expect(within(second).getByRole("button", { name: "Approve Zimbrel" })).toBeTruthy();
  });

  it("keeps a failed steering note for retry, clears it on success and can request without a note", async () => {
    const current = playingView();
    let fail = true;
    const base = "/api/sessions/session-001";
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, current),
      ["POST " + base + "/steer"]: () => fail ? apiError(503, "try_again") : json(200, { version: 5 }),
      ["POST " + base + "/suggest-now"]: () => json(200, { version: 5 }),
    }));
    render(<ParentApp />);
    const user = userEvent.setup();
    const input = await screen.findByRole<HTMLInputElement>("textbox", { name: "Tell the helper" });
    expect(screen.queryByRole("button", { name: "Send note" })).toBeNull();
    await user.type(input, "  Keep the glimfin friendly  ");
    await user.click(screen.getByRole("button", { name: "Send note" }));
    expect(input.value).toBe("  Keep the glimfin friendly  ");
    expect(screen.getByText("try_again message")).toBeTruthy();
    fail = false;
    await user.click(screen.getByRole("button", { name: "Send note" }));
    expect(input.value).toBe("");
    expect(screen.getByText("Helper told: Keep the glimfin friendly")).toBeTruthy();
    expect(bodies(calls, "POST", base + "/steer")).toEqual([
      { text: "Keep the glimfin friendly" }, { text: "Keep the glimfin friendly" },
    ]);
    await user.type(input, "Unsaved idea");
    await user.click(screen.getByRole("button", { name: "Give me an idea" }));
    expect(input.value).toBe("Unsaved idea");
    expect(screen.getByText("Waiting for the next idea...")).toBeTruthy();
    expect(bodies(calls, "POST", base + "/suggest-now")).toEqual([{}]);
  });
});

it("ends play, shows the saved story and returns to setup for the next session", async () => {
  const view = makeView({ whisper: false });
  view.state.status = "playing";
  let ended = false;
  let attempts = 0;
  const calls = fakeServer(signedInRoutes({
    "GET /api/sessions/current": () => ended ? apiError(404, "no_open_session") : json(200, view),
    "POST /api/sessions/session-001/end?campaign_id=adventure-1": () => {
      if (++attempts === 1) return apiError(503, "end_failed");
      ended = true;
      return json(200, { version: 9 });
    },
    "GET /api/campaigns/adventure-1": () => json(200, { story_so_far: "The vimbrel woke." }),
    "GET /api/campaigns": () => json(200, []),
  }));
  const fetch = globalThis.fetch;
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  vi.stubGlobal("fetch", async (...args: Parameters<typeof fetch>) => {
    const response = await fetch(...args);
    if (ended && String(args[0]).includes("/end?")) await pending;
    return response;
  });
  render(<ParentApp />);
  await userEvent.click(await screen.findByRole("button", { name: "End session" }));
  expect(attempts).toBe(0);
  await userEvent.click(screen.getByRole("button", { name: "Keep playing" }));
  expect(screen.queryByRole("dialog", { name: "End session" })).toBeNull();
  expect(attempts).toBe(0);
  await userEvent.click(screen.getByRole("button", { name: "End session" }));
  await userEvent.click(screen.getByRole("button", { name: "End the session" }));
  expect(await screen.findByText(/end_failed/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "End the session" }));
  const busy = screen.getByRole<HTMLButtonElement>("button", { name: "Ending session..." });
  expect(busy.disabled).toBe(true);
  await userEvent.click(busy);
  await act(async () => release());
  expect(await screen.findByRole("heading", { name: "Session ended" })).toBeTruthy();
  expect(await screen.findByText("The vimbrel woke.")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Set up the next session" }));
  expect(await screen.findByTestId("setup-page")).toBeTruthy();
  expect(callsTo(calls, "POST", "/api/sessions/session-001/end?campaign_id=adventure-1")).toHaveLength(2);
});

it("builds an ordered encounter, targets the current seat, and returns to free play", async () => {
  const view = makeView({ whisper: false }, [
    player("p1", "Child A", "Vemlin"), player("p2", "Child B", "Nuvrel"),
  ]);
  view.state.status = "playing";
  view.state.enemies = [{ name: "Zimblet", detail: "" }];
  const url = "/api/sessions/session-001/encounter";
  const actions = "/api/sessions/session-001/action-sets";
  const calls = fakeServer(signedInRoutes({
    "GET /api/sessions/current": () => json(200, view),
    ["POST " + url]: (call) => {
      if (JSON.stringify(call.body).includes('"start"')) {
        view.state.encounter = { order: [
          { kind: "seat", id: "p2" }, { kind: "seat", id: "p1" }, { kind: "enemy", id: "Zimblet" },
        ], index: 0 };
      } else if (JSON.stringify(call.body).includes('"next"')) {
        view.state.encounter!.index += 1;
      } else {
        view.state.encounter = null;
      }
      return json(200, { version: 8 });
    },
    ["POST " + actions]: () => json(201, { id: "act-12", version: 12 }),
  }));
  render(<ParentApp />);
  await userEvent.click(await screen.findByRole("tab", { name: "Turn order" }));
  const panel = await screen.findByRole("region", { name: "Turn order" });
  const button = (name: string) => within(panel).getByRole<HTMLButtonElement>("button", { name });
  expect(button("Start turns").disabled).toBe(true);
  for (const name of ["Vemlin", "Zimblet", "Nuvrel"]) await userEvent.click(button("Add " + name));
  await userEvent.click(button("Remove Zimblet from order"));
  await userEvent.click(button("Move Nuvrel earlier"));
  await userEvent.click(button("Add Zimblet"));
  await userEvent.click(button("Start turns"));
  const selected = () => screen.getByTestId("action-for-seat").querySelector<HTMLButtonElement>('[aria-pressed="true"]')!;
  await waitFor(() => expect(selected().value).toBe("p2"));
  await userEvent.type(screen.getByTestId("action-choice-0"), "Hum");
  await userEvent.type(screen.getByTestId("action-choice-1"), "Hop");
  await userEvent.click(screen.getByRole("checkbox", { name: "Does not use the turn" }));
  await userEvent.click(screen.getByTestId("show-action-set"));
  expect(bodies(calls, "POST", actions)).toEqual([
    { seen_action_set_id: null, seen_picks: 0, prompt: "What do you do?", choices: ["Hum", "Hop"], for_seat: "p2", quick: true },
  ]);
  await userEvent.click(screen.getByRole("button", { name: "Next: Vemlin" }));
  await waitFor(() => expect(selected().value).toBe("p1"));
  await userEvent.click(screen.getByRole("button", { name: "Next: Zimblet" }));
  await waitFor(() => expect(selected().value).toBe(""));
  expect(within(panel).getByText("Zimblet", { selector: "strong" })).toBeTruthy();
  expect(selected().textContent).toBe("Everyone");
  await userEvent.type(screen.getByTestId("action-choice-0"), "Sing");
  await userEvent.type(screen.getByTestId("action-choice-1"), "Spin");
  await userEvent.click(screen.getByTestId("show-action-set"));
  expect(bodies(calls, "POST", actions)[1]).toEqual({ seen_action_set_id: null, seen_picks: 0, prompt: "What do you do?", choices: ["Sing", "Spin"] });
  await userEvent.click(screen.getByRole("button", { name: "End turns" }));
  expect(await within(panel).findByRole("button", { name: "Start turns" })).toBeTruthy();
  expect(bodies(calls, "POST", url)).toEqual([
    { op: "start", order: [
      {kind: "seat", id: "p2"}, {kind: "seat", id: "p1"}, {kind: "enemy", id: "Zimblet"},
    ] }, { op: "next" }, { op: "next" }, { op: "end" },
  ]);
});

it.each([
  { target: "", expected: { prompt: "What do you do?", choices: ["Hum", "Hop"] } },
  { target: "p2", expected: { prompt: "What do you do?", choices: ["Hum", "Hop"], for_seat: "p2" } },
])("submits the parent's selected target '$target' during p1's turn", async ({ target, expected }) => {
  const view = makeView({ whisper: false }, [
    player("p1", "Child A", "Vemlin"), player("p2", "Child B", "Nuvrel"),
  ]);
  view.state.status = "playing";
  view.state.encounter = { order: [{ kind: "seat", id: "p1" }, { kind: "seat", id: "p2" }], index: 0 };
  const actions = "/api/sessions/session-001/action-sets";
  const calls = fakeServer(signedInRoutes({
    "GET /api/sessions/current": () => json(200, view),
    ["POST " + actions]: () => json(201, { id: "act-12", version: 12 }),
  }));
  render(<ParentApp />);
  const selector = await screen.findByTestId("action-for-seat");
  expect(within(selector).getByText("Vemlin").getAttribute("aria-pressed")).toBe("true");
  await userEvent.click(within(selector).getByText(target ? "Nuvrel" : "Everyone"));
  await userEvent.type(screen.getByTestId("action-choice-0"), "Hum");
  await userEvent.type(screen.getByTestId("action-choice-1"), "Hop");
  await userEvent.click(screen.getByTestId("show-action-set"));
  expect(bodies(calls, "POST", actions)).toEqual([{ ...expected, seen_action_set_id: null, seen_picks: 0 }]);
});

it.each(["lobby", "playing"] as const)("prepares and reviews shelf pictures while %s", async (status) => {
  const view = makeView();
  view.state.status = status;
  const shelf = "/api/campaigns/adventure-1/shelf";
  const file = "/api/files/adventure-1/session-001/";
  const first = "img-aaaaaaaaaaaa.jpg";
  const second = "img-bbbbbbbbbbbb.jpg";
  view.state.pending_images = [
    { image_id: first, purpose: "shelf", title: "Vimble", seat: null },
    { image_id: second, purpose: "shelf", title: "Pevrin", seat: null },
    { image_id: "img-cccccccccccc.jpg", purpose: "scene", seat: null },
  ];
  const urls = fakeObjectUrls();
  try {
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      ["GET " + shelf]: () => json(200, []),
      ["GET " + file + first]: () => picture(),
      ["GET " + file + second]: () => picture(),
      ["POST " + shelf + "/pregenerate"]: () => json(202, { job_ids: ["job-1", "job-2"] }),
      ["POST " + shelf + "/" + first + "/approve"]: () => json(200, { ok: true }),
      ["POST " + shelf + "/" + second + "/reject"]: () => json(200, { ok: true }),
    }));
    render(<ParentApp />);
    if (status === "playing") await userEvent.click(await screen.findByText("Prepare more pictures"));
    const panel = within(await screen.findByRole("region", { name: "Pictures for tonight" }));
    expect(panel.getAllByRole("button")).toHaveLength(5);
    const input = panel.getByRole<HTMLTextAreaElement>("textbox");
    const generate = panel.getByRole<HTMLButtonElement>("button", { name: "Generate pictures" });
    expect(generate.disabled).toBe(true);
    await userEvent.click(input);
    await userEvent.paste(Array(13).fill("Miv").join("\n"));
    expect(generate.disabled).toBe(true);
    await userEvent.clear(input);
    await userEvent.paste("  Nuvrel \n\nRilvor ");
    await userEvent.click(generate);
    expect(bodies(calls, "POST", shelf + "/pregenerate")).toEqual([{ titles: ["Nuvrel", "Rilvor"] }]);
    expect(input.value).toBe("");
    expect((await panel.findByRole<HTMLImageElement>("img", { name: "Vimble" })).src).toMatch(/^blob:/);
    expect(callsTo(calls, "GET", file + first)[0].headers.get(TOKEN_HEADER)).toBe(TOKEN);
    await userEvent.click(panel.getByRole("button", { name: "Approve Vimble for tonight" }));
    await userEvent.click(panel.getByRole("button", { name: "Reject Pevrin" }));
    expect(bodies(calls, "POST", shelf + "/" + first + "/approve")).toEqual([{}]);
    expect(bodies(calls, "POST", shelf + "/" + second + "/reject")).toEqual([{}]);
    expect(screen.queryByTestId("pending-" + first)).toBeNull();
  } finally {
    cleanup();
    urls.restore();
  }
});

it("reorders the shelf after a scene change and shows the chosen campaign picture", async () => {
  const view = makeView();
  view.state.status = "playing";
  view.state.scene.title = "VIMBLE";
  const shelf = "/api/campaigns/adventure-1/shelf";
  const entries = ["Rilvor", "Vimble"].map((title, index) => ({
    title, shelf_id: index ? "img-aaaaaaaaaaaa.jpg" : "img-bbbbbbbbbbbb.jpg",
    url: "/api/files/adventure-1/shelf/" + (index ? "img-aaaaaaaaaaaa.jpg" : "img-bbbbbbbbbbbb.jpg"),
    created_at: "2026-01-01T00:00:00Z",
  }));
  const show = "/api/sessions/session-001/shelf/img-aaaaaaaaaaaa.jpg/show";
  const urls = fakeObjectUrls();
  try {
    const calls = fakeServer(signedInRoutes({
      "GET /api/sessions/current": () => json(200, view),
      ["GET " + shelf]: () => json(200, entries),
      ["GET " + entries[0].url]: () => picture(),
      ["GET " + entries[1].url]: () => picture(),
      "GET /api/files/adventure-1/shelf/img-cccccccccccc.jpg": () => picture(),
      ["POST " + show]: () => json(200, { version: 3 }),
    }));
    render(<ParentApp />);
    const panel = within(await screen.findByRole("region", { name: "Picture shelf" }));
    const labels = () => panel.getAllByRole("button").map((button) => button.getAttribute("aria-label"));
    await waitFor(() => expect(labels()).toEqual(["Show Vimble", "Show Rilvor"]));
    expect((await panel.findByRole<HTMLImageElement>("img", { name: "Vimble" })).src).toMatch(/^blob:/);
    expect(callsTo(calls, "GET", entries[1].url)[0].headers.get(TOKEN_HEADER)).toBe(TOKEN);
    const reads = callsTo(calls, "GET", shelf).length;
    entries.push({ title: "Nuvrel", shelf_id: "img-cccccccccccc.jpg",
      url: "/api/files/adventure-1/shelf/img-cccccccccccc.jpg", created_at: "2026-01-02T00:00:00Z" });
    view.state.scene.title = "Rilvor";
    view.state.version += 1;
    act(() => {
      sockets[0].triggerOpen();
      sockets[0].triggerMessage({ type: "ready" });
      sockets[0].triggerMessage({ topic: "session.state", ts: "2026-01-01T00:00:00Z",
        payload: { version: view.state.version }, schema_version: 1 });
    });
    await waitFor(() => expect(labels()).toEqual(["Show Rilvor", "Show Vimble", "Show Nuvrel"]));
    expect(callsTo(calls, "GET", shelf).length).toBeGreaterThan(reads);
    await userEvent.click(panel.getByRole("button", { name: "Show Vimble" }));
    expect(bodies(calls, "POST", show)).toEqual([{}]);
  } finally {
    cleanup();
    urls.restore();
  }
});
