import { describe, expect, it, vi } from "vitest";

import {
  ApiClient,
  ApiError,
  TOKEN_HEADER,
  TOKEN_STORAGE_KEY,
  memoryTokenStore,
  sessionImagePath,
  sessionTokenStore,
} from "./api";
import type { StorageLike } from "./api";

interface Call {
  url: string;
  init: RequestInit;
}

function fakeFetch(
  respond: (url: string, init: RequestInit) => Response = () =>
    new Response(JSON.stringify({ ok: true }), { status: 200 }),
): { fetchImpl: (url: string, init?: RequestInit) => Promise<Response>; calls: Call[] } {
  const calls: Call[] = [];
  return {
    calls,
    fetchImpl: async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return respond(url, init);
    },
  };
}

function headerOf(call: Call, name: string): string | null {
  return new Headers(call.init.headers).get(name);
}

function fakeStorage(): StorageLike & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (k) => data.get(k) ?? null,
    setItem: (k, v) => {
      data.set(k, v);
    },
    removeItem: (k) => {
      data.delete(k);
    },
  };
}

const TOKEN = "A".repeat(43);

describe("request wrapper", () => {
  it("sends the stored token in the X-Dnd-Token header on every call", async () => {
    const { fetchImpl, calls } = fakeFetch();
    const tokens = memoryTokenStore();
    tokens.set(TOKEN);
    const api = new ApiClient({ fetchImpl, tokens });
    await api.get("/api/campaigns");
    await api.post("/api/campaigns", { name: "Adventure 1" });
    await api.getAuthStatus();
    await api.loginPin("1234");
    expect(TOKEN_HEADER).toBe("X-Dnd-Token");
    expect(calls).toHaveLength(4);
    for (const call of calls) {
      expect(headerOf(call, TOKEN_HEADER)).toBe(TOKEN);
      // Never in the URL.
      expect(call.url).not.toContain(TOKEN);
      expect(call.url).not.toContain("?");
    }
  });

  it("sends no token header when signed out", async () => {
    const { fetchImpl, calls } = fakeFetch();
    const api = new ApiClient({ fetchImpl, tokens: memoryTokenStore() });
    await api.getAuthStatus();
    expect(headerOf(calls[0], TOKEN_HEADER)).toBeNull();
  });

  it("posts JSON bodies with the PIN only", async () => {
    const { fetchImpl, calls } = fakeFetch(
      () => new Response(JSON.stringify({ token: TOKEN }), { status: 200 }),
    );
    const api = new ApiClient({ fetchImpl, tokens: memoryTokenStore() });
    expect(await api.setupPin("97531864")).toEqual({ token: TOKEN });
    expect(calls[0].url).toBe("/api/auth/pin/setup");
    expect(calls[0].init.method).toBe("POST");
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ pin: "97531864" });
    expect(headerOf(calls[0], "Content-Type")).toBe("application/json");
    await api.loginPin("1234");
    expect(calls[1].url).toBe("/api/auth/pin/login");
  });

  it("turns the error body into an ApiError with code, message and Retry-After", async () => {
    const { fetchImpl } = fakeFetch(
      () =>
        new Response(
          JSON.stringify({ error: { code: "pin_locked", message: "try again in 900 seconds" } }),
          { status: 423, headers: { "Retry-After": "900" } },
        ),
    );
    const api = new ApiClient({ fetchImpl, tokens: memoryTokenStore() });
    const err = await api.loginPin("1234").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    const apiErr = err as ApiError;
    expect(apiErr.status).toBe(423);
    expect(apiErr.code).toBe("pin_locked");
    expect(apiErr.message).toBe("try again in 900 seconds");
    expect(apiErr.retryAfterSeconds).toBe(900);
  });

  it("handles a non-JSON error body", async () => {
    const { fetchImpl } = fakeFetch(() => new Response("bad gateway", { status: 502 }));
    const api = new ApiClient({ fetchImpl, tokens: memoryTokenStore() });
    const err = (await api.getAuthStatus().catch((e: unknown) => e)) as ApiError;
    expect(err.code).toBe("http_error");
    expect(err.status).toBe(502);
    expect(err.retryAfterSeconds).toBeNull();
  });

  it("clears a refused token and reports it", async () => {
    const { fetchImpl } = fakeFetch(
      () =>
        new Response(JSON.stringify({ error: { code: "auth_invalid", message: "expired" } }), {
          status: 401,
        }),
    );
    const tokens = memoryTokenStore();
    tokens.set(TOKEN);
    const onUnauthorized = vi.fn();
    const api = new ApiClient({ fetchImpl, tokens, onUnauthorized });
    await expect(api.get("/api/campaigns")).rejects.toBeInstanceOf(ApiError);
    expect(tokens.get()).toBeNull();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("keeps the token on a wrong-PIN 401 (that is not a token problem)", async () => {
    const { fetchImpl } = fakeFetch(
      () =>
        new Response(JSON.stringify({ error: { code: "pin_invalid", message: "wrong" } }), {
          status: 401,
        }),
    );
    const tokens = memoryTokenStore();
    tokens.set(TOKEN);
    const onUnauthorized = vi.fn();
    const api = new ApiClient({ fetchImpl, tokens, onUnauthorized });
    await expect(api.loginPin("1234")).rejects.toBeInstanceOf(ApiError);
    expect(tokens.get()).toBe(TOKEN);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("refuses paths outside /api/", async () => {
    const { fetchImpl, calls } = fakeFetch();
    const api = new ApiClient({ fetchImpl, tokens: memoryTokenStore() });
    await expect(api.get("https://example.com/api/x")).rejects.toThrow(/\/api\//);
    expect(calls).toHaveLength(0);
  });
});

describe("session token store", () => {
  it("keeps the token in sessionStorage only", () => {
    const storage = fakeStorage();
    const store = sessionTokenStore(storage);
    expect(store.get()).toBeNull();
    store.set(TOKEN);
    expect(storage.data.get(TOKEN_STORAGE_KEY)).toBe(TOKEN);
    expect(store.get()).toBe(TOKEN);
    store.clear();
    expect(store.get()).toBeNull();
    expect(storage.data.size).toBe(0);
  });

  it("falls back to memory when storage is unavailable or throws", () => {
    const memory = sessionTokenStore(null);
    memory.set(TOKEN);
    expect(memory.get()).toBe(TOKEN);
    const throwing: StorageLike = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new Error("denied");
      },
      removeItem: () => {
        throw new Error("denied");
      },
    };
    const store = sessionTokenStore(throwing);
    expect(() => store.set(TOKEN)).not.toThrow();
    expect(store.get()).toBeNull();
    expect(() => store.clear()).not.toThrow();
  });

  it("uses no storage at all in a non-browser environment by default", () => {
    // vitest runs in node: there is no window, so the default store is in memory.
    const store = sessionTokenStore();
    store.set(TOKEN);
    expect(store.get()).toBe(TOKEN);
  });
});

describe("getBlob (pictures)", () => {
  it("fetches through the wrapper with the token header, never in the URL", async () => {
    const { fetchImpl, calls } = fakeFetch(
      () => new Response(new TextEncoder().encode("JPEG"), { status: 200 }),
    );
    const tokens = memoryTokenStore();
    tokens.set(TOKEN);
    const api = new ApiClient({ fetchImpl, tokens });
    const path = sessionImagePath("adventure-1", "session-001", "img-0123456789ab.jpg");
    expect(path).toBe("/api/files/adventure-1/session-001/img-0123456789ab.jpg");
    const blob = await api.getBlob(path);
    expect(await blob.text()).toBe("JPEG");
    expect(calls[0]!.url).toBe(path);
    expect(calls[0]!.url).not.toContain(TOKEN);
    expect(headerOf(calls[0]!, TOKEN_HEADER)).toBe(TOKEN);
    expect(calls[0]!.init.method).toBe("GET");
  });

  it("turns a refusal into an ApiError with its code", async () => {
    const { fetchImpl } = fakeFetch(
      () =>
        new Response(JSON.stringify({ error: { code: "not_approved", message: "no" } }), {
          status: 403,
        }),
    );
    const api = new ApiClient({ fetchImpl, tokens: memoryTokenStore() });
    await expect(api.getBlob("/api/files/a/session-001/img-0123456789ab.jpg")).rejects.toMatchObject({
      status: 403,
      code: "not_approved",
    });
  });

  it("clears a refused token like every other call", async () => {
    const { fetchImpl } = fakeFetch(
      () =>
        new Response(JSON.stringify({ error: { code: "auth_invalid", message: "no" } }), {
          status: 401,
        }),
    );
    const tokens = memoryTokenStore();
    tokens.set(TOKEN);
    const onUnauthorized = vi.fn();
    const api = new ApiClient({ fetchImpl, tokens, onUnauthorized });
    await expect(api.getBlob("/api/files/a/session-001/img-0123456789ab.jpg")).rejects.toBeInstanceOf(
      ApiError,
    );
    expect(tokens.get()).toBeNull();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });
});
