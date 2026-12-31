// The Play page's pictures and the parent's notices, driven like a user: the real ParentApp with
// its real request wrapper and WebSocket client; fetch is a fake server, WebSocket a fake socket,
// and URL.createObjectURL / revokeObjectURL are recorders.

import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { settings } from "./settings.testutil";
import { TOKEN_HEADER, TOKEN_STORAGE_KEY } from "../../shared/api";
import { installFakeWebSocket } from "../../shared/fakeSocket.testutil";
import type { FakeSocket } from "../../shared/fakeSocket.testutil";
import {
  apiError,
  callsTo,
  fakeObjectUrls,
  fakeServer,
  json,
  picture,
} from "../../shared/fakeServer.testutil";
import type { FakeObjectUrls, Route } from "../../shared/fakeServer.testutil";
import type { ParentView, PendingImage } from "../../shared/types";
import ParentApp from "../App";
import { addNotice, MAX_NOTICES, parseNotice } from "./Notices";

const TOKEN = "T".repeat(43);
const IMG_A = "img-aaaaaaaaaaaa.jpg";
const IMG_B = "img-bbbbbbbbbbbb.jpg";
const FILES = "/api/files/adventure-1/session-001";

function view(
  pending: PendingImage[] = [],
  mainImageId: string | null = null,
  openJobs: string[] = [],
): ParentView {
  return {
    campaign: { id: "adventure-1", name: "Adventure 1" },
    session: {
      id: "session-001",
      name: "Session 1",
      options: { whisper: false, players: 1, view_mode: "per-child", picture_interval_s: 60 },
    },
    state: {
      status: "playing",
      version: 9,
      players: [
        { seat: "p1", label: "Child A", character_id: "zip", name: "Zip", avatar_image_id: null },
      ],
      scene: { title: "Moss Meadow", detail: "" },
      activity: { title: "", detail: "" },
      npcs: [],
      enemies: [],
      main_image_id: mainImageId,
      pending_images: pending,
      action_set: null,
      open_jobs: openJobs,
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

function scene(imageId: string): PendingImage {
  return { image_id: imageId, purpose: "scene", seat: null };
}

let sockets: FakeSocket[];
let urls: FakeObjectUrls;

beforeEach(() => {
  window.sessionStorage.clear();
  window.sessionStorage.setItem(TOKEN_STORAGE_KEY, TOKEN);
  sockets = installFakeWebSocket(vi.stubGlobal);
  urls = fakeObjectUrls();
});

afterEach(() => {
  cleanup();
  urls.restore();
  vi.unstubAllGlobals();
});

function routes(extra: Record<string, Route>): Record<string, Route> {
  return { "GET /api/auth/status": () => json(200, { pin_set: true }), ...extra };
}

function ready(): void {
  act(() => {
    sockets[0]!.triggerOpen();
    sockets[0]!.triggerMessage({ type: "ready" });
  });
}

function envelope(topic: string, payload: Record<string, unknown>): void {
  act(() => {
    sockets[0]!.triggerMessage({ topic, ts: "2026-12-29T18:00:00Z", payload, schema_version: 1 });
  });
}

it("refreshes the parent transcript when a speech message arrives", async () => {
  const current = view();
  current.session.options.whisper = true;
  let lines: { ts: string; text: string; confidence: number }[] = [];
  let paused = false;
  fakeServer(routes({
    "GET /api/sessions/current": () => json(200, current),
    "GET /api/settings": () => {
      const data = settings();
      data.values.mic_paused = paused;
      return json(200, data);
    },
    "GET /api/sessions/session-001/transcript": () => json(200, {
      status: paused ? "Not listening" : "Listening", mic_paused: paused, lines,
    }),
  }));
  render(<ParentApp />);
  await screen.findByRole("button", { name: "Listening" });
  ready();
  await userEvent.click(screen.getByRole("tab", { name: "What I heard" }));
  lines = [{ ts: "2026-12-29T18:00:00Z", text: "Find the glowbim", confidence: 0.8 }];
  envelope("transcript", lines[0]!);
  expect(await screen.findByText("Find the glowbim")).toBeTruthy();
  expect(screen.getByRole("button", { name: /^Listening · \d+ s ago$/ }).getAttribute("aria-pressed")).toBe("false");
  paused = true;
  envelope("notices", { level: "info", source: "mic", message: "Microphone paused elsewhere." });
  expect((await screen.findByRole("button", { name: "Microphone paused" })).getAttribute("aria-pressed")).toBe("true");
});

describe("Pictures on the Play page", () => {
  it("asks for a picture with Picture now and shows that it is being made", async () => {
    let current = view();
    current.state.scene = { title: "Rivlen", detail: "A silver stair" };
    const calls = fakeServer(
      routes({
        "GET /api/settings": () => json(200, settings()),
        "GET /api/sessions/current": () => json(200, current),
        "POST /api/sessions/session-001/images/request": () => {
          current = view([], null, ["job-10"]);
          return json(202, { job_id: "job-10", version: 10 });
        },
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    expect((await screen.findByTestId("no-pending-pictures")).textContent).toContain("Nothing is waiting");
    await user.click(screen.getByTestId("picture-now"));
    const path = "/api/sessions/session-001/images/request";
    const field = () => screen.getByRole<HTMLTextAreaElement>("textbox", { name: "What should this picture show?" });
    expect(field().value).toBe("Rivlen A silver stair");
    await screen.findByText(/Soft watercolor/);
    await user.type(field(), "{Enter}");
    expect(screen.getByRole("dialog")).toBeTruthy();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByTestId("picture-now"));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(callsTo(calls, "POST", path)).toHaveLength(0);
    await user.click(screen.getByTestId("picture-now"));
    await user.click(screen.getByRole("button", { name: "Make the picture" }));
    expect((await screen.findByTestId("pictures-in-progress")).textContent).toBe(
      "Making 1 picture...",
    );
    const posted = callsTo(calls, "POST", "/api/sessions/session-001/images/request");
    expect(posted.map(call => call.body)).toEqual([{}]);
    expect(posted[0]!.headers.get(TOKEN_HEADER)).toBe(TOKEN);
  });

  it("shows the running request age and origin in the making row", async () => {
    const current = view([], null, ["job-3"]);
    const start = Date.parse("2026-01-01T12:00:00Z");
    const clock = vi.spyOn(Date, "now").mockReturnValue(start + 62000);
    try {
      current.state.jobs = [{
        job_id: "job-3", title: "Rivlen", seat: null, purpose: "scene",
        origin: "timer", requested_at: "2026-01-01T12:00:00Z",
      }];
      fakeServer(routes({ "GET /api/sessions/current": () => json(200, current) }));
      render(<ParentApp />);
      const row = await screen.findByTestId("making-job-3");
      expect(row.textContent).toContain("Picture being madeRivlen 1:02 so far · usually about a minute · made by the timer");
      clock.mockReturnValue(start + 63000);
      await waitFor(() => expect(row.textContent).toContain("1:03"), { timeout: 2500 });
    } finally {
      clock.mockRestore();
    }
  });

  it("keeps the new picture request disabled until the server answers", async () => {
    fakeServer(routes({ "GET /api/sessions/current": () => json(200, view()) }));
    const previous = globalThis.fetch;
    let finish!: (response: Response) => void;
    const fetch = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) =>
      String(input).endsWith("/images/request") ? new Promise(resolve => { finish = resolve; }) : previous(input, init));
    render(<ParentApp />);
    const button = await screen.findByRole<HTMLButtonElement>("button", { name: "+ New picture" });
    await userEvent.click(button);
    await userEvent.click(screen.getByRole("button", { name: "Make the picture" }));
    expect(button.disabled).toBe(true);
    await userEvent.click(button);
    expect(fetch.mock.calls.filter(([url]) => String(url).endsWith("/images/request"))).toHaveLength(1);
    await act(async () => finish(json(202, { job_id: "job-1", version: 10 })));
    expect(button.disabled).toBe(false);
  });

  it("adds a picture kept for later to the strip and marks it when shown", async () => {
    const current = view([scene(IMG_A)]);
    const path = `/api/sessions/session-001/images/${IMG_A}/approve`;
    const shelf = "/api/campaigns/adventure-1/shelf";
    const url = `/api/files/adventure-1/shelf/${IMG_A}`;
    const show = `/api/sessions/session-001/shelf/${IMG_A}/show`;
    const entry = { title: "Rilvor", shelf_id: IMG_A, url, created_at: "2026-01-01T00:00:00Z" };
    const calls = fakeServer(routes({
      "GET /api/sessions/current": () => json(200, current),
      ["GET " + shelf]: () => json(200, current.state.pending_images.length ? [] : [entry]),
      ["GET " + url]: () => picture(),
      [`GET ${FILES}/${IMG_A}`]: () => picture(),
      ["POST " + path]: () => {
        current.state.pending_images = [];
        return json(200, { version: ++current.state.version });
      },
      ["POST " + show]: () => {
        current.state.main_image_id = IMG_A;
        return json(200, { version: ++current.state.version });
      },
    }));
    render(<ParentApp />);
    await userEvent.click(await screen.findByRole("button", { name: "Keep for later" }));
    expect(callsTo(calls, "POST", path).map(call => call.body)).toEqual([{ keep_for_later: true }]);
    const thumb = await screen.findByRole("button", { name: "Show Rilvor" });
    expect(thumb.closest('[data-testid="now-bar"]')).toBeTruthy();
    expect(thumb.getAttribute("aria-pressed")).toBe("false");
    await userEvent.click(thumb);
    await waitFor(() => expect(thumb.getAttribute("aria-pressed")).toBe("true"));
    expect(callsTo(calls, "POST", show)).toHaveLength(1);
  });

  it("offers to make or show the matching scene picture after a scene change", async () => {
    const current = view([], IMG_A);
    current.state.scene.title = "Vimrel";
    const entries = [IMG_A, IMG_B].map((id, i) => ({
      shelf_id: id, title: i ? "Rilvor" : "Vimrel", created_at: "2026-01-01T00:00:00Z", url: FILES + "/" + id,
    }));
    const show = `/api/sessions/session-001/shelf/${IMG_B}/show`;
    const calls = fakeServer(routes({
      "GET /api/sessions/current": () => json(200, current),
      "GET /api/campaigns/adventure-1/shelf": () => json(200, entries),
      ["GET " + FILES + "/" + IMG_A]: () => picture(),
      ["GET " + FILES + "/" + IMG_B]: () => picture(),
      ["POST " + show]: () => json(200, { version: 12 }),
    }));
    render(<ParentApp />);
    await screen.findByRole("button", { name: "Show Vimrel" });
    ready();
    current.state.scene.title = "Pevrin";
    envelope("session.state", { version: ++current.state.version });
    await screen.findByRole("button", { name: "Make a picture of this" });
    current.state.scene.title = "Rilvor";
    envelope("session.state", { version: ++current.state.version });
    await userEvent.click(await screen.findByRole("button", { name: "Show the matching picture" }));
    expect(callsTo(calls, "POST", show)).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Make a picture of this" })).toBeNull();
  });

  it("keeps a refused description for retry and shows it on both tray rows", async () => {
    const current = view();
    const description = "Blue mist around Nuvrel";
    const path = "/api/sessions/session-001/images/request";
    const calls = fakeServer(routes({
      "GET /api/sessions/current": () => json(200, current),
      ["POST " + path]: () => apiError(422, "out_of_range", {}, "Shorten the description"),
    }));
    render(<ParentApp />);
    await userEvent.click(await screen.findByRole("button", { name: "Make a picture of this" }));
    const field = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "What should this picture show?" });
    await userEvent.clear(field);
    await userEvent.type(field, description);
    await userEvent.click(screen.getByRole("button", { name: "Make the picture" }));
    await screen.findByText("Shorten the description");
    expect(field.value).toBe(description);
    expect(callsTo(calls, "POST", path).map(call => call.body)).toEqual([{ description }]);
    current.state.pending_images = [{ ...scene(IMG_A), description }];
    current.state.jobs = [{ purpose: "scene", job_id: "job-2", seat: null, title: "Nuvrel",
      origin: "parent", requested_at: "2026-01-01T00:00:00Z", description: "Amber mist" }];
    ready();
    envelope("session.state", { version: ++current.state.version });
    expect((await screen.findByTitle(description)).textContent).toBe(description);
    expect(screen.getByTitle("Amber mist").textContent).toBe("Amber mist");
  });

  it("explains a full queue", async () => {
    fakeServer(
      routes({
        "GET /api/sessions/current": () => json(200, view([], null, ["job-1", "job-2"])),
        "POST /api/sessions/session-001/images/request": () => apiError(409, "image_queue_full", {}, "Two pictures are already being made."),
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.click(await screen.findByTestId("picture-now"));
    await user.click(screen.getByRole("button", { name: "Make the picture" }));
    expect((await screen.findByTestId("picture-request-error")).textContent).toContain(
      "already being made",
    );
  });

  it("shows a pending picture from an object URL fetched with the token, never a plain address", async () => {
    const calls = fakeServer(
      routes({
        "GET /api/sessions/current": () => json(200, view([scene(IMG_A)])),
        [`GET ${FILES}/${IMG_A}`]: () => picture(),
      }),
    );
    render(<ParentApp />);
    const img = (await screen.findByTestId(`pending-picture-${IMG_A}`)) as HTMLImageElement;
    expect(img.getAttribute("src")).toBe("blob:fake-1");
    expect(img.getAttribute("src")).not.toContain("/api/");
    const fetched = callsTo(calls, "GET", `${FILES}/${IMG_A}`);
    expect(fetched).toHaveLength(1);
    expect(fetched[0]!.headers.get(TOKEN_HEADER)).toBe(TOKEN);
    expect(fetched[0]!.url).not.toContain(TOKEN);
    // No image anywhere on the page points at the API directly.
    for (const el of Array.from(document.querySelectorAll("img"))) {
      expect(el.getAttribute("src")!.startsWith("blob:")).toBe(true);
    }
  });

  it("approves a picture, then shows it as the children's picture and releases the old URL", async () => {
    let current = view([scene(IMG_A)]);
    const calls = fakeServer(
      routes({
        "GET /api/sessions/current": () => json(200, current),
        [`GET ${FILES}/${IMG_A}`]: () => picture(),
        [`POST /api/sessions/session-001/images/${IMG_A}/approve`]: () => {
          current = view([], IMG_A);
          return json(200, { version: 11 });
        },
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await screen.findByTestId(`pending-picture-${IMG_A}`);
    await user.click(screen.getByTestId(`approve-${IMG_A}`));
    const shown = (await screen.findByTestId("parent-main-picture")) as HTMLImageElement;
    expect(shown.getAttribute("src")).toBe("blob:fake-2");
    expect(screen.queryByTestId(`pending-${IMG_A}`)).toBeNull();
    expect(callsTo(calls, "POST", `/api/sessions/session-001/images/${IMG_A}/approve`)).toHaveLength(1);
    // The pending card's object URL was released when the card went away.
    expect(urls.revoked).toContain("blob:fake-1");
    expect(urls.live()).toEqual(["blob:fake-2"]);
  });

  it("rejects a picture and releases its object URL", async () => {
    let current = view([scene(IMG_A), scene(IMG_B)]);
    const calls = fakeServer(
      routes({
        "GET /api/sessions/current": () => json(200, current),
        [`GET ${FILES}/${IMG_A}`]: () => picture("A"),
        [`GET ${FILES}/${IMG_B}`]: () => picture("B"),
        [`POST /api/sessions/session-001/images/${IMG_B}/reject`]: () => {
          current = view([scene(IMG_A)]);
          return json(200, { version: 12 });
        },
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await screen.findByTestId(`pending-picture-${IMG_A}`);
    const imgB = (await screen.findByTestId(`pending-picture-${IMG_B}`)) as HTMLImageElement;
    const urlB = imgB.getAttribute("src")!;
    await user.click(screen.getByTestId(`reject-${IMG_B}`));
    await waitFor(() => expect(screen.queryByTestId(`pending-${IMG_B}`)).toBeNull());
    expect(callsTo(calls, "POST", `/api/sessions/session-001/images/${IMG_B}/reject`)).toHaveLength(1);
    expect(urls.revoked).toEqual([urlB]);
    expect(screen.getByTestId(`pending-picture-${IMG_A}`)).toBeTruthy();
  });

  it("re-reads the view when a decision was already made elsewhere", async () => {
    let current = view([scene(IMG_A)]);
    const calls = fakeServer(
      routes({
        "GET /api/sessions/current": () => json(200, current),
        [`GET ${FILES}/${IMG_A}`]: () => picture(),
        [`POST /api/sessions/session-001/images/${IMG_A}/approve`]: () => {
          current = view();
          return apiError(409, "image_not_pending");
        },
      }),
    );
    const user = userEvent.setup();
    render(<ParentApp />);
    await user.click(await screen.findByTestId(`approve-${IMG_A}`));
    await waitFor(() => expect(screen.queryByTestId(`pending-${IMG_A}`)).toBeNull());
    expect(callsTo(calls, "GET", "/api/sessions/current").length).toBeGreaterThanOrEqual(2);
  });

  it("re-reads the view on an images.pending message", async () => {
    let current = view();
    const calls = fakeServer(
      routes({
        "GET /api/sessions/current": () => json(200, current),
        [`GET ${FILES}/${IMG_A}`]: () => picture(),
      }),
    );
    render(<ParentApp />);
    await screen.findByTestId("no-pending-pictures");
    ready();
    const before = callsTo(calls, "GET", "/api/sessions/current").length;
    current = view([scene(IMG_A)]);
    envelope("images.pending", { pending: [scene(IMG_A)] });
    await screen.findByTestId(`pending-picture-${IMG_A}`);
    expect(callsTo(calls, "GET", "/api/sessions/current").length).toBeGreaterThan(before);
  });

  it("releases every object URL when the page goes away", async () => {
    fakeServer(
      routes({
        "GET /api/sessions/current": () => json(200, view([scene(IMG_A)], IMG_B)),
        [`GET ${FILES}/${IMG_A}`]: () => picture("A"),
        [`GET ${FILES}/${IMG_B}`]: () => picture("B"),
      }),
    );
    const { unmount } = render(<ParentApp />);
    await screen.findByTestId(`pending-picture-${IMG_A}`);
    await screen.findByTestId("parent-main-picture");
    expect(urls.live()).toHaveLength(2);
    unmount();
    expect(urls.live()).toEqual([]);
  });

  it("says so when a picture cannot be loaded", async () => {
    fakeServer(
      routes({
        "GET /api/sessions/current": () => json(200, view([scene(IMG_A)])),
        [`GET ${FILES}/${IMG_A}`]: () => apiError(404, "image_not_found"),
      }),
    );
    render(<ParentApp />);
    await waitFor(() =>
      expect(screen.getByTestId(`pending-picture-${IMG_A}-loading`).textContent).toContain(
        "could not be loaded",
      ),
    );
    expect(urls.created).toEqual([]);
  });
});

describe("Notices", () => {
  it("counts identical notices and clears them when the session changes or closes", async () => {
    let current: ParentView | null = view();
    fakeServer(routes({
      "GET /api/sessions/current": () => current ? json(200, current) : apiError(404, "no_open_session"),
      "GET /api/campaigns": () => json(200, []),
    }));
    render(<ParentApp />);
    await screen.findByTestId("play-page");
    ready();
    const message = { level: "warn", source: "text", message: "No ideas came through." };
    envelope("notices", message);
    envelope("notices", message);
    expect(screen.getAllByTestId("notice")).toHaveLength(1);
    expect(screen.getByTestId("notice").textContent).toContain("No ideas came through. (2)");
    current.session.id = "session-002";
    envelope("session.state", { version: 10 });
    await waitFor(() => expect(screen.queryByTestId("notice")).toBeNull());
    envelope("notices", message);
    expect(screen.getByTestId("notice").textContent).not.toContain("(2)");
    current = null;
    envelope("session.state", { version: 11 });
    await screen.findByTestId("setup-page");
    expect(screen.queryByTestId("notice")).toBeNull();
  });

  it("lists a picture-failure notice from the WebSocket and dismisses it", async () => {
    fakeServer(routes({ "GET /api/sessions/current": () => json(200, view()) }));
    const user = userEvent.setup();
    render(<ParentApp />);
    await screen.findByTestId("pending-pictures");
    ready();
    envelope("notices", {
      level: "warn",
      source: "image",
      message: "A picture could not be made (the picture tool took too long).",
    });
    const notice = await screen.findByTestId("notice");
    expect(notice.textContent).toContain("took too long");
    expect(notice.getAttribute("data-source")).toBe("image");
    await user.click(screen.getByRole("button", { name: "Dismiss notice" }));
    expect(screen.queryByTestId("notice")).toBeNull();
  });

  it("ignores a malformed notice and keeps only the newest few", () => {
    expect(parseNotice({ level: "loud", source: "image", message: "x" })).toBeNull();
    expect(parseNotice({ level: "warn", source: "image" })).toBeNull();
    expect(parseNotice({ level: "info", source: "pairing", message: "ok" })).toEqual({
      level: "info",
      source: "pairing",
      message: "ok",
    });
    let list: ReturnType<typeof addNotice> = [];
    for (let id = 1; id <= MAX_NOTICES + 3; id++) {
      list = addNotice(list, { id, level: "info", source: "image", message: `n${id}` });
    }
    expect(list.map((n) => n.id)).toEqual([4, 5, 6, 7, 8]);
  });
});

it("uploads the selected avatar reference and approves or redoes the lobby preview", async () => {
  const user = userEvent.setup();
  const portrait = { image_id: IMG_A, purpose: "avatar" as const, seat: "p1" };
  const current = view([]);
  current.state.status = "lobby";
  const upload = "/api/sessions/session-001/players/p1/avatar";
  const decision = `/api/sessions/session-001/images/${IMG_A}`;
  const calls = fakeServer(routes({
    "GET /api/sessions/current": () => json(200, current),
    [`POST ${upload}`]: () => {
      current.state.pending_images = [portrait];
      return json(202, { job_id: "job-7", version: 7 });
    },
    [`GET ${FILES}/${IMG_A}`]: () => picture(),
    [`POST ${upload}?redo=${IMG_A}`]: () => json(202, { version: 8 }),
    [`POST ${decision}/approve`]: () => {
      current.state.pending_images = [];
      current.state.players[0]!.avatar_image_id = IMG_A;
      return json(200, { version: 10 });
    },
  }));
  render(<ParentApp />);
  const input = await screen.findByLabelText(/Reference picture/);
  const file = new File(["reference"], "sketch.png", { type: "image/png" });
  await user.upload(input, file);
  await user.click(screen.getByRole("button", { name: "Make avatar" }));
  const redo = await screen.findByRole("button", { name: "Redo avatar" });
  const first = callsTo(calls, "POST", upload)[0]!;
  expect((first.body as FormData).get("reference")).toBe(file);
  expect(first.headers.get("X-Dnd-Token")).toBe(TOKEN);
  expect(first.headers.has("Content-Type")).toBe(false);
  await user.click(redo);
  await waitFor(() => expect(callsTo(calls, "POST", `${upload}?redo=${IMG_A}`)).toHaveLength(1));
  await user.click(screen.getByRole("button", { name: "Approve avatar" }));
  const approved = await screen.findByAltText("Approved avatar");
  expect(approved.getAttribute("src")).toMatch(/^blob:/);
});

it("disables generation for the seat with an open avatar job", async () => {
  const current = view([]);
  current.state.status = "lobby";
  current.open_avatar_seats = ["p1"];
  fakeServer(routes({ "GET /api/sessions/current": () => json(200, current) }));
  render(<ParentApp />);
  const button = await screen.findByRole("button", { name: "Make avatar" });
  expect((button as HTMLButtonElement).disabled).toBe(true);
});

it("requests a retained-reference redo from the play page", async () => {
  const current = view([{ image_id: IMG_A, purpose: "avatar", seat: "p1" }]);
  const redo = `/api/sessions/session-001/players/p1/avatar?redo=${IMG_A}`;
  const calls = fakeServer(routes({
    "GET /api/sessions/current": () => json(200, current),
    [`GET ${FILES}/${IMG_A}`]: () => picture(),
    [`POST ${redo}`]: () => json(202, { version: 10 }),
  }));
  render(<ParentApp />);
  await screen.findByRole("button", { name: "Keep avatar" });
  expect(screen.queryByRole("button", { name: "Show the children" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Keep for later" })).toBeNull();
  await userEvent.click(await screen.findByRole("button", { name: "Redo avatar" }));
  expect(callsTo(calls, "POST", redo)).toHaveLength(1);
  expect(callsTo(calls, "POST", redo)[0]!.body).toBeUndefined();
});
