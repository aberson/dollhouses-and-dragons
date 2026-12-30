import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ApiClient, memoryTokenStore } from "../../shared/api";
import { PinLogin } from "./PinLogin";
import { PinSetup } from "./PinSetup";
import {
  PIN_MAX,
  PIN_MIN,
  checkSetupFields,
  digitsOnly,
  formatCountdown,
  submitLogin,
  submitSetup,
} from "./pinForm";

function apiAnswering(status: number, body: unknown, headers: Record<string, string> = {}) {
  const calls: { url: string; body: unknown }[] = [];
  const api = new ApiClient({
    tokens: memoryTokenStore(),
    fetchImpl: async (url, init = {}) => {
      calls.push({ url, body: init.body === undefined ? undefined : JSON.parse(String(init.body)) });
      return new Response(JSON.stringify(body), { status, headers });
    },
  });
  return { api, calls };
}

function apiError(status: number, code: string, headers: Record<string, string> = {}) {
  return apiAnswering(status, { error: { code, message: `${code} message` } }, headers);
}

describe("pin rules", () => {
  it("mirror the backend limits", () => {
    expect(PIN_MIN).toBe(4);
    expect(PIN_MAX).toBe(12);
  });

  it("keeps only ASCII digits, at most PIN_MAX", () => {
    expect(digitsOnly("12a3 4")).toBe("1234");
    expect(digitsOnly("\uff11\uff12\uff13\uff14")).toBe("");
    expect(digitsOnly("1".repeat(20))).toBe("1".repeat(PIN_MAX));
  });

  it("formats the countdown", () => {
    expect(formatCountdown(65)).toBe("1:05");
    expect(formatCountdown(0.2)).toBe("0:01");
    expect(formatCountdown(-3)).toBe("0:00");
  });

  it("checks setup fields before any request", () => {
    expect(checkSetupFields("123", "123")).toMatchObject({ kind: "field", field: "pin" });
    expect(checkSetupFields("1".repeat(13), "1".repeat(13))).toMatchObject({ field: "pin" });
    expect(checkSetupFields("12a4", "12a4")).toMatchObject({ field: "pin" });
    expect(checkSetupFields("1234", "1235")).toMatchObject({ field: "confirm" });
    expect(checkSetupFields("1234", "1234")).toBeNull();
  });
});

describe("submitSetup", () => {
  it("sends only the PIN and returns the token", async () => {
    const { api, calls } = apiAnswering(200, { token: "t".repeat(43) });
    expect(await submitSetup(api, "97531864", "97531864")).toEqual({
      kind: "ok",
      token: "t".repeat(43),
    });
    expect(calls).toEqual([{ url: "/api/auth/pin/setup", body: { pin: "97531864" } }]);
  });

  it("does not call the server when the fields are wrong", async () => {
    const { api, calls } = apiAnswering(200, { token: "x" });
    expect((await submitSetup(api, "1234", "4321")).kind).toBe("field");
    expect(calls).toHaveLength(0);
  });

  it("explains the host-only rule", async () => {
    const { api } = apiError(403, "pin_setup_loopback_only");
    const result = await submitSetup(api, "1234", "1234");
    expect(result).toMatchObject({ kind: "error", pinAlreadySet: false });
    expect(result.kind === "error" && result.message).toMatch(/host computer/);
  });

  it("switches to sign-in when a PIN already exists", async () => {
    const { api } = apiError(409, "pin_already_set");
    expect(await submitSetup(api, "1234", "1234")).toMatchObject({
      kind: "error",
      pinAlreadySet: true,
    });
  });

  it("maps a server format refusal to the PIN field", async () => {
    const { api } = apiError(422, "pin_format_invalid");
    expect(await submitSetup(api, "1234", "1234")).toMatchObject({ kind: "field", field: "pin" });
  });
});

describe("submitLogin", () => {
  it("returns the token on success", async () => {
    const { api, calls } = apiAnswering(200, { token: "t".repeat(43) });
    expect(await submitLogin(api, "1234")).toEqual({ kind: "ok", token: "t".repeat(43) });
    expect(calls[0]).toEqual({ url: "/api/auth/pin/login", body: { pin: "1234" } });
  });

  it("reports a wrong PIN", async () => {
    const { api } = apiError(401, "pin_invalid");
    expect((await submitLogin(api, "1234")).kind).toBe("wrong");
  });

  it("locks for the Retry-After seconds", async () => {
    const { api } = apiError(423, "pin_locked", { "Retry-After": "900" });
    expect(await submitLogin(api, "1234")).toEqual({ kind: "locked", seconds: 900 });
  });

  it("locks even without a Retry-After header", async () => {
    const { api } = apiError(423, "pin_locked");
    const result = await submitLogin(api, "1234");
    expect(result.kind).toBe("locked");
    expect(result.kind === "locked" && result.seconds).toBeGreaterThan(0);
  });

  it("goes to setup when no PIN is set", async () => {
    const { api } = apiError(412, "pin_not_set");
    expect(await submitLogin(api, "1234")).toMatchObject({ kind: "error", pinNotSet: true });
  });

  it("refuses a too-short PIN without a request", async () => {
    const { api, calls } = apiAnswering(200, { token: "x" });
    expect((await submitLogin(api, "12")).kind).toBe("wrong");
    expect(calls).toHaveLength(0);
  });
});

describe("components render", () => {
  const api = new ApiClient({
    tokens: memoryTokenStore(),
    fetchImpl: async () => new Response("{}"),
  });

  it("PinSetup has two password fields limited to PIN_MAX digits", () => {
    const html = renderToStaticMarkup(<PinSetup api={api} onSuccess={() => undefined} />);
    expect(html).toContain('data-testid="pin-setup"');
    expect(html.match(/type="password"/g)).toHaveLength(2);
    expect(html.match(new RegExp(`maxLength="${PIN_MAX}"`, "gi"))).toHaveLength(2);
    expect(html).toContain("Save PIN");
  });

  it("PinLogin has one password field and a sign-in button", () => {
    const html = renderToStaticMarkup(<PinLogin api={api} onSuccess={() => undefined} />);
    expect(html).toContain('data-testid="pin-login"');
    expect(html.match(/type="password"/g)).toHaveLength(1);
    expect(html).toContain("Sign in");
  });
});
