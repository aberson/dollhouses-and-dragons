// The child screen's main picture, driven like a user: the real ChildApp with its real request
// wrapper; fetch is a fake server and URL.createObjectURL / revokeObjectURL are recorders.

import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CHILD_TOKEN_STORAGE_KEY, TOKEN_HEADER } from "../shared/api";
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
import type { FakeObjectUrls } from "../shared/fakeServer.testutil";
import type { ChildView } from "../shared/types";
import ChildApp from "./App";

const CHILD_TOKEN = "C".repeat(43);
const URL_A = "/api/files/adventure-1/session-001/img-aaaaaaaaaaaa.jpg";
const URL_B = "/api/files/adventure-1/session-001/img-bbbbbbbbbbbb.jpg";

function childView(overrides: Partial<ChildView> = {}): ChildView {
  return {
    status: "playing",
    version: 5,
    view_mode: "per-child",
    me: { seat: "p1", name: "Captain Pebble", avatar_url: null },
    party: [],
    scene_title: "Moss Meadow",
    main_image_url: null,
    action_set: null,
    turn: null,
    ...overrides,
  };
}

let sockets: FakeSocket[];
let urls: FakeObjectUrls;

beforeEach(() => {
  window.sessionStorage.clear();
  window.sessionStorage.setItem(CHILD_TOKEN_STORAGE_KEY, CHILD_TOKEN);
  sockets = installFakeWebSocket(vi.stubGlobal);
  urls = fakeObjectUrls();
});

afterEach(() => {
  cleanup();
  urls.restore();
  vi.unstubAllGlobals();
});

function signal(version: number): void {
  act(() => {
    sockets[0]!.triggerOpen();
    sockets[0]!.triggerMessage({ type: "ready" });
    sockets[0]!.triggerMessage({
      topic: "session.state",
      ts: "2026-12-29T18:00:00Z",
      payload: { version },
      schema_version: 1,
    });
  });
}

describe("MainPicture", () => {
  it("shows the scene title until a picture is approved", async () => {
    const calls = fakeServer({ "GET /api/child/view": () => json(200, childView()) });
    render(<ChildApp />);
    expect((await screen.findByTestId("scene-title")).textContent).toBe("Moss Meadow");
    expect(screen.queryByTestId("main-picture")).toBeNull();
    expect(calls.filter((c) => c.url.startsWith("/api/files/"))).toEqual([]);
  });

  it("loads the approved picture with the child token and shows it from an object URL", async () => {
    const calls = fakeServer({
      "GET /api/child/view": () => json(200, childView({ main_image_url: URL_A })),
      [`GET ${URL_A}`]: () => picture(),
    });
    render(<ChildApp />);
    const img = (await screen.findByTestId("main-picture")) as HTMLImageElement;
    expect(img.getAttribute("src")).toBe("blob:fake-1");
    expect(img.getAttribute("alt")).toBe("Moss Meadow");
    const fetched = callsTo(calls, "GET", URL_A);
    expect(fetched).toHaveLength(1);
    expect(fetched[0]!.headers.get(TOKEN_HEADER)).toBe(CHILD_TOKEN);
    expect(screen.getByTestId("scene-title").textContent).toBe("Moss Meadow");
  });

  it("swaps to a newly approved picture and releases the old object URL", async () => {
    let current = childView({ main_image_url: URL_A });
    fakeServer({
      "GET /api/child/view": () => json(200, current),
      [`GET ${URL_A}`]: () => picture("A"),
      [`GET ${URL_B}`]: () => picture("B"),
    });
    render(<ChildApp />);
    await screen.findByTestId("main-picture");
    current = childView({ main_image_url: URL_B, version: 6 });
    signal(6);
    await waitFor(() =>
      expect(screen.getByTestId("main-picture").getAttribute("src")).toBe("blob:fake-2"),
    );
    expect(urls.revoked).toEqual(["blob:fake-1"]);
    expect(urls.live()).toEqual(["blob:fake-2"]);
  });

  it("falls back to the scene title when the picture is refused", async () => {
    fakeServer({
      "GET /api/child/view": () => json(200, childView({ main_image_url: URL_A })),
      [`GET ${URL_A}`]: () => apiError(403, "not_approved"),
    });
    render(<ChildApp />);
    await waitFor(() => expect(screen.getByTestId("scene-title").textContent).toBe("Moss Meadow"));
    expect(screen.queryByTestId("main-picture")).toBeNull();
    expect(urls.created).toEqual([]);
  });

  it("releases the object URL when the device is unpaired", async () => {
    let current: ChildView | null = childView({ main_image_url: URL_A });
    fakeServer({
      "GET /api/child/view": () =>
        current === null ? apiError(403, "child_seat_gone") : json(200, current),
      [`GET ${URL_A}`]: () => picture(),
    });
    render(<ChildApp />);
    await screen.findByTestId("main-picture");
    current = null;
    signal(7);
    await screen.findByTestId("pair-code-input");
    expect(urls.live()).toEqual([]);
  });
});

it.each(["per-child", "party"] as const)("fetches the approved %s avatar with the child token", async (mode) => {
  const seat = { seat: "p1", name: "Brumplefin", avatar_url: URL_B };
  const current = childView({
    view_mode: mode,
    me: mode === "per-child" ? seat : null,
    party: mode === "party" ? [seat] : [],
  });
  const calls = fakeServer({
    "GET /api/child/view": () => json(200, current),
    [`GET ${URL_B}`]: () => picture(),
  });
  render(<ChildApp />);
  const image = await screen.findByRole("img", { name: "Brumplefin" });
  expect(image.getAttribute("src")).toBe("blob:fake-1");
  expect(callsTo(calls, "GET", URL_B)[0]!.headers.get("X-Dnd-Token")).toBe(CHILD_TOKEN);
});
