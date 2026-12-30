// Screen Wake Lock: keeps a child device's screen awake while it shows the game.
// Adapted from the toybox project (MIT), same author.
// Feature-detected; a silent no-op on browsers without the API (older iPadOS, desktop Safari).
// https://developer.mozilla.org/en-US/docs/Web/API/Screen_Wake_Lock_API

export interface WakeLockSentinel {
  released: boolean;
  release: () => Promise<void>;
  addEventListener: (type: "release", listener: () => void) => void;
}

interface NavigatorWakeLock {
  request: (type: "screen") => Promise<WakeLockSentinel>;
}

function getApi(): NavigatorWakeLock | null {
  if (typeof navigator === "undefined") return null;
  const nav = navigator as Navigator & { wakeLock?: NavigatorWakeLock };
  return nav.wakeLock ?? null;
}

// Acquire a screen wake lock: the sentinel, or null when the API is missing or the browser refuses
// (permissions policy, page not visible). Stateless: the caller owns and releases the sentinel.
export async function acquireWakeLock(): Promise<WakeLockSentinel | null> {
  const api = getApi();
  if (api === null) return null;
  try {
    return await api.request("screen");
  } catch {
    return null;
  }
}

// Release a held sentinel. Idempotent and silent: null is a no-op, and a sentinel that is already
// released (or a browser refusal) is swallowed, so cleanup paths need no checks.
export async function releaseWakeLock(sentinel: WakeLockSentinel | null): Promise<void> {
  if (sentinel === null) return;
  try {
    await sentinel.release();
  } catch {
    // Already released or refused.
  }
}

// Hold a screen wake lock until the returned function is called. The browser drops the lock
// whenever the page is hidden, so it is taken again each time the page becomes visible.
// Single-flight: at most one request is pending and at most one sentinel is held. A visibility
// change while a request is pending asks for one more try once it settles (only if it got
// nothing), and a request that settles after the stop is released at once.
export function holdScreenWakeLock(): () => void {
  let active = true;
  let sentinel: WakeLockSentinel | null = null;
  let pending = false;
  let retry = false;

  const held = (): boolean => sentinel !== null && !sentinel.released;
  const visible = (): boolean =>
    typeof document === "undefined" || document.visibilityState === "visible";

  const acquire = (): void => {
    if (!active || held()) return;
    if (pending) {
      retry = true;
      return;
    }
    pending = true;
    retry = false;
    void acquireWakeLock().then((next) => {
      pending = false;
      if (!active) {
        void releaseWakeLock(next);
        return;
      }
      if (next !== null) {
        // Never hold two: drop any earlier sentinel before keeping the new one.
        if (sentinel !== null && sentinel !== next) void releaseWakeLock(sentinel);
        sentinel = next;
      }
      const again = retry;
      retry = false;
      if (again && visible()) acquire();
    });
  };

  const onVisibility = (): void => {
    if (visible()) acquire();
  };

  acquire();
  if (typeof document !== "undefined") {
    document.addEventListener("visibilitychange", onVisibility);
  }
  return () => {
    active = false;
    if (typeof document !== "undefined") {
      document.removeEventListener("visibilitychange", onVisibility);
    }
    const last = sentinel;
    sentinel = null;
    void releaseWakeLock(last);
  };
}
