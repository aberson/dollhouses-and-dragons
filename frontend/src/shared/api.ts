// Shared REST client: the one request wrapper every API call goes through.
//
// It attaches the parent token in the X-Dnd-Token header (the only place the backend reads it;
// never the URL), sends JSON, and turns the backend's error body
// {"error": {"code", "message"}} into an ApiError with a stable `code`.
// Adapted from the toybox project (MIT), same author.

// Mirrors TOKEN_HEADER in src/dnd/core/auth.py; tests/test_auth.py checks that they match.
export const TOKEN_HEADER = "X-Dnd-Token";
export const TOKEN_STORAGE_KEY = "dnd.parentToken";
// The child device's token (from pairing) is kept under its own key, never the parent's.
export const CHILD_TOKEN_STORAGE_KEY = "dnd.childToken";

// The WebSocket endpoint (src/dnd/ws/server.py WS_PATH). The token never goes in this URL: the
// clients send it as their first message ({"type": "auth", token}).
export const WS_PATH = "/ws";

export interface LocationLike {
  protocol: string;
  host: string;
}

// ws://<the page's own host>/ws: the same origin the page came from, so the backend's Origin
// allow-list (derived from its Host allow-list) admits it, and in development the Vite dev server
// proxies it. No query string, ever.
export function wsUrl(location: LocationLike = window.location): string {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}${WS_PATH}`;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  // Seconds from the Retry-After header (sent with 423 pin_locked), or null.
  readonly retryAfterSeconds: number | null;

  constructor(status: number, code: string, message: string, retryAfterSeconds: number | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

// --- token storage --------------------------------------------------------------------------
//
// The parent token lives only for the browser session (sessionStorage): closing the tab or the
// browser signs the parent out. Never localStorage, never a cookie.

export interface TokenStore {
  get(): string | null;
  set(token: string): void;
  clear(): void;
}

export type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

function browserSessionStorage(): StorageLike | null {
  try {
    if (typeof window === "undefined") return null;
    return window.sessionStorage;
  } catch {
    return null; // storage disabled by the browser
  }
}

export function memoryTokenStore(): TokenStore {
  let value: string | null = null;
  return {
    get: () => value,
    set: (token) => {
      value = token;
    },
    clear: () => {
      value = null;
    },
  };
}

export function sessionTokenStore(
  storage: StorageLike | null = browserSessionStorage(),
  key: string = TOKEN_STORAGE_KEY,
): TokenStore {
  if (storage === null) return memoryTokenStore();
  return {
    get: () => {
      try {
        const token = storage.getItem(key);
        return token !== null && token !== "" ? token : null;
      } catch {
        return null;
      }
    },
    set: (token) => {
      try {
        storage.setItem(key, token);
      } catch {
        // quota or privacy mode: the token then lasts only until reload
      }
    },
    clear: () => {
      try {
        storage.removeItem(key);
      } catch {
        // nothing to clear
      }
    },
  };
}

// --- client ---------------------------------------------------------------------------------

export interface FetchLike {
  (input: string, init?: RequestInit): Promise<Response>;
}

export interface ApiClientOptions {
  baseUrl?: string;
  fetchImpl?: FetchLike;
  tokens?: TokenStore;
  // Called after a request that carried a token is refused as unauthenticated (the token has
  // expired or was revoked); the stored token has already been cleared.
  onUnauthorized?: () => void;
}

export interface RequestOptions {
  signal?: AbortSignal;
}

export interface AuthStatus {
  pin_set: boolean;
}

export interface TokenResponse {
  token: string;
}

const UNAUTHENTICATED_CODES = new Set(["auth_required", "auth_invalid"]);

function parseRetryAfter(value: string | null): number | null {
  if (value === null) return null;
  const seconds = Number(value);
  return Number.isFinite(seconds) && seconds >= 0 ? Math.ceil(seconds) : null;
}

function errorFromBody(status: number, body: unknown, retryAfter: number | null): ApiError {
  if (typeof body === "object" && body !== null && "error" in body) {
    const error = (body as { error: unknown }).error;
    if (typeof error === "object" && error !== null) {
      const rec = error as Record<string, unknown>;
      if (typeof rec["code"] === "string") {
        const message = typeof rec["message"] === "string" ? rec["message"] : rec["code"];
        return new ApiError(status, rec["code"], message, retryAfter);
      }
    }
  }
  return new ApiError(status, "http_error", `request failed (${status})`, retryAfter);
}

function parseBody(text: string): unknown {
  if (text.length === 0) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

// The gated picture route (src/dnd/game/views.py image_url; GET /api/files/{cid}/{sid}/{id}).
export function sessionImagePath(campaignId: string, sessionId: string, imageId: string): string {
  return `/api/files/${campaignId}/${sessionId}/${imageId}`;
}

export function isAbortError(err: unknown): boolean {
  if (err === null || typeof err !== "object") return false;
  return (err as { name?: unknown }).name === "AbortError";
}

export class ApiClient {
  private readonly baseUrl: string;
  private readonly fetchImpl: FetchLike;
  readonly tokens: TokenStore;
  private readonly onUnauthorized: () => void;

  constructor(options: ApiClientOptions = {}) {
    this.baseUrl = options.baseUrl ?? "";
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
    this.tokens = options.tokens ?? sessionTokenStore();
    this.onUnauthorized = options.onUnauthorized ?? (() => undefined);
  }

  // Sends one request with the token header; a failed response becomes an ApiError (and a
  // refused token is cleared). Returns the successful response, body unread.
  private async send(path: string, init: RequestInit): Promise<Response> {
    if (!path.startsWith("/api/")) {
      throw new Error(`API paths start with /api/: ${path}`);
    }
    const headers = new Headers(init.headers ?? {});
    const token = this.tokens.get();
    if (token !== null) {
      headers.set(TOKEN_HEADER, token);
    }
    if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const resp = await this.fetchImpl(this.baseUrl + path, { ...init, headers });
    if (!resp.ok) {
      const error = errorFromBody(
        resp.status,
        parseBody(await resp.text()),
        parseRetryAfter(resp.headers.get("Retry-After")),
      );
      if (resp.status === 401 && token !== null && UNAUTHENTICATED_CODES.has(error.code)) {
        this.tokens.clear();
        this.onUnauthorized();
      }
      throw error;
    }
    return resp;
  }

  async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const resp = await this.send(path, init);
    return parseBody(await resp.text()) as T;
  }

  // A picture (or any file) through the same wrapper: the token goes in the header, never the
  // URL. Pages show it from an object URL (URL.createObjectURL), because an <img src> cannot
  // send the header.
  async getBlob(path: string, opts: RequestOptions = {}): Promise<Blob> {
    const resp = await this.send(path, { method: "GET", signal: opts.signal });
    return resp.blob();
  }

  get<T>(path: string, opts: RequestOptions = {}): Promise<T> {
    return this.request<T>(path, { method: "GET", signal: opts.signal });
  }

  post<T>(path: string, body: unknown, opts: RequestOptions = {}): Promise<T> {
    return this.request<T>(path, {
      method: "POST",
      body: JSON.stringify(body),
      signal: opts.signal,
    });
  }

  getAuthStatus(opts: RequestOptions = {}): Promise<AuthStatus> {
    return this.get<AuthStatus>("/api/auth/status", opts);
  }

  // First-run setup; the backend accepts it only from the host itself and only once.
  setupPin(pin: string, opts: RequestOptions = {}): Promise<TokenResponse> {
    return this.post<TokenResponse>("/api/auth/pin/setup", { pin }, opts);
  }

  loginPin(pin: string, opts: RequestOptions = {}): Promise<TokenResponse> {
    return this.post<TokenResponse>("/api/auth/pin/login", { pin }, opts);
  }
}
