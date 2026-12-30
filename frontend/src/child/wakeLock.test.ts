// wakeLock.ts with a fake navigator.wakeLock and document (node environment).
// Adapted from the toybox project's wake-lock tests (MIT), same author.

import { afterEach, describe, expect, it, vi } from "vitest";
import type { Mock } from "vitest";

import { acquireWakeLock, holdScreenWakeLock, releaseWakeLock } from "./wakeLock";
import type { WakeLockSentinel } from "./wakeLock";

interface FakeSentinel extends WakeLockSentinel {
  release: Mock<[], Promise<void>>;
}

function sentinel(): FakeSentinel {
  const s: FakeSentinel = {
    released: false,
    release: vi.fn(async () => {
      s.released = true;
    }),
    addEventListener: vi.fn(),
  };
  return s;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("acquireWakeLock", () => {
  it("returns null without the API", async () => {
    vi.stubGlobal("navigator", {});
    expect(await acquireWakeLock()).toBeNull();
  });

  it("requests a screen lock and returns its sentinel", async () => {
    const held = sentinel();
    const request = vi.fn(async () => held);
    vi.stubGlobal("navigator", { wakeLock: { request } });
    expect(await acquireWakeLock()).toBe(held);
    expect(request).toHaveBeenCalledWith("screen");
  });

  it("returns null when the browser refuses", async () => {
    vi.stubGlobal("navigator", {
      wakeLock: { request: vi.fn(async () => Promise.reject(new Error("NotAllowedError"))) },
    });
    expect(await acquireWakeLock()).toBeNull();
  });
});

describe("releaseWakeLock", () => {
  it("releases a sentinel and ignores null or a failing release", async () => {
    const held = sentinel();
    await releaseWakeLock(held);
    expect(held.release).toHaveBeenCalledTimes(1);
    await expect(releaseWakeLock(null)).resolves.toBeUndefined();
    held.release.mockRejectedValueOnce(new Error("already released"));
    await expect(releaseWakeLock(held)).resolves.toBeUndefined();
  });
});

describe("holdScreenWakeLock", () => {
  function fakeDocument(): {
    doc: { visibilityState: string; addEventListener: unknown; removeEventListener: unknown };
    fire: (state?: string) => void;
  } {
    let handler: (() => void) | null = null;
    const doc = {
      visibilityState: "visible",
      addEventListener: vi.fn((_type: string, h: () => void) => {
        handler = h;
      }),
      removeEventListener: vi.fn(() => {
        handler = null;
      }),
    };
    return {
      doc,
      fire: (state = "visible") => {
        doc.visibilityState = state;
        handler?.();
      },
    };
  }

  // A fake wake-lock API whose requests stay pending until the test settles them.
  function deferredApi(): {
    request: Mock;
    made: FakeSentinel[];
    settle: (index: number, result?: "grant" | "refuse") => Promise<void>;
  } {
    const made: FakeSentinel[] = [];
    const settlers: ((result: "grant" | "refuse") => void)[] = [];
    const request = vi.fn(
      () =>
        new Promise<WakeLockSentinel>((resolve, reject) => {
          settlers.push((result) => {
            if (result === "refuse") {
              reject(new Error("NotAllowedError"));
              return;
            }
            const s = sentinel();
            made.push(s);
            resolve(s);
          });
        }),
    );
    vi.stubGlobal("navigator", { wakeLock: { request } });
    return {
      request,
      made,
      settle: async (index, result = "grant") => {
        settlers[index]!(result);
        // Let acquireWakeLock's await and the holder's .then run.
        for (let i = 0; i < 5; i += 1) await Promise.resolve();
      },
    };
  }

  function heldCount(made: FakeSentinel[]): number {
    return made.filter((s) => !s.released).length;
  }

  it("visibility changes while a request is pending start no second request", async () => {
    const api = deferredApi();
    const { doc, fire } = fakeDocument();
    vi.stubGlobal("document", doc);
    const stop = holdScreenWakeLock();
    expect(api.request).toHaveBeenCalledTimes(1);
    fire("hidden");
    fire("visible");
    fire("hidden");
    fire("visible");
    expect(api.request).toHaveBeenCalledTimes(1);
    await api.settle(0);
    // The first request got a lock, so the visibility changes need no further request.
    expect(api.request).toHaveBeenCalledTimes(1);
    expect(heldCount(api.made)).toBe(1);
    stop();
    expect(heldCount(api.made)).toBe(0);
    expect(doc.removeEventListener).toHaveBeenCalled();
  });

  it("a request that settles after the stop is released at once", async () => {
    const api = deferredApi();
    vi.stubGlobal("document", fakeDocument().doc);
    const stop = holdScreenWakeLock();
    stop();
    await api.settle(0);
    expect(api.made).toHaveLength(1);
    expect(api.made[0]!.release).toHaveBeenCalledTimes(1);
    expect(heldCount(api.made)).toBe(0);
  });

  it("takes a new lock when the page is visible again after the browser dropped it", async () => {
    const api = deferredApi();
    const { doc, fire } = fakeDocument();
    vi.stubGlobal("document", doc);
    const stop = holdScreenWakeLock();
    await api.settle(0);
    fire("visible");
    expect(api.request).toHaveBeenCalledTimes(1); // still held: nothing to do
    api.made[0]!.released = true; // the page was hidden and the browser let go
    fire("visible");
    expect(api.request).toHaveBeenCalledTimes(2);
    await api.settle(1);
    expect(heldCount(api.made)).toBe(1);
    stop();
    expect(heldCount(api.made)).toBe(0);
  });

  it("tries once more after a refused request if the page became visible meanwhile", async () => {
    const api = deferredApi();
    const { doc, fire } = fakeDocument();
    vi.stubGlobal("document", doc);
    const stop = holdScreenWakeLock();
    fire("hidden");
    fire("visible");
    await api.settle(0, "refuse");
    expect(api.request).toHaveBeenCalledTimes(2);
    await api.settle(1, "refuse");
    // No visibility change during the second request: no loop.
    expect(api.request).toHaveBeenCalledTimes(2);
    stop();
  });

  it("does not ask while the page is hidden", async () => {
    const api = deferredApi();
    const { doc, fire } = fakeDocument();
    vi.stubGlobal("document", doc);
    const stop = holdScreenWakeLock();
    await api.settle(0, "refuse");
    fire("hidden");
    expect(api.request).toHaveBeenCalledTimes(1);
    stop();
  });
});
