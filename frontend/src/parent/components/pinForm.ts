// PIN rules and the submit logic behind PinSetup and PinLogin, kept free of React so it can be
// tested directly.
//
// PIN_MIN and PIN_MAX mirror src/dnd/core/pin.py (PIN_MIN_LENGTH, PIN_MAX_LENGTH);
// tests/test_auth.py checks that they match.

import { ApiError, isAbortError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";

export const PIN_MIN = 4;
export const PIN_MAX = 12;

// Keep only ASCII digits, at most PIN_MAX of them (the backend refuses anything else).
export function digitsOnly(s: string): string {
  return s.replace(/[^0-9]+/g, "").slice(0, PIN_MAX);
}

// MM:SS for the lockout countdown. 65 -> "1:05".
export function formatCountdown(totalSeconds: number): string {
  const safe = Math.max(0, Math.ceil(totalSeconds));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export type SetupResult =
  | { kind: "ok"; token: string }
  | { kind: "field"; field: "pin" | "confirm"; message: string }
  | { kind: "error"; message: string; pinAlreadySet: boolean }
  | { kind: "aborted" };

export function checkSetupFields(pin: string, confirm: string): SetupResult | null {
  if (pin.length < PIN_MIN || pin.length > PIN_MAX || digitsOnly(pin) !== pin) {
    return { kind: "field", field: "pin", message: `Use ${PIN_MIN} to ${PIN_MAX} digits.` };
  }
  if (pin !== confirm) {
    return { kind: "field", field: "confirm", message: "The two PINs do not match." };
  }
  return null;
}

function failureMessage(err: unknown, action: string): string {
  if (err instanceof ApiError) return `${action} failed: ${err.message}`;
  if (err instanceof Error) return `${action} failed: ${err.message}`;
  return `${action} failed`;
}

export async function submitSetup(
  api: ApiClient,
  pin: string,
  confirm: string,
  signal?: AbortSignal,
): Promise<SetupResult> {
  const fieldError = checkSetupFields(pin, confirm);
  if (fieldError !== null) return fieldError;
  try {
    const { token } = await api.setupPin(pin, { signal });
    return { kind: "ok", token };
  } catch (err) {
    if (isAbortError(err)) return { kind: "aborted" };
    if (err instanceof ApiError && err.code === "pin_setup_loopback_only") {
      return {
        kind: "error",
        message: "The PIN can only be set on the host computer. Open this page there.",
        pinAlreadySet: false,
      };
    }
    if (err instanceof ApiError && err.code === "pin_already_set") {
      return { kind: "error", message: "A PIN is already set. Sign in.", pinAlreadySet: true };
    }
    if (err instanceof ApiError && err.code === "pin_format_invalid") {
      return { kind: "field", field: "pin", message: `Use ${PIN_MIN} to ${PIN_MAX} digits.` };
    }
    return { kind: "error", message: failureMessage(err, "Setup"), pinAlreadySet: false };
  }
}

export type LoginResult =
  | { kind: "ok"; token: string }
  | { kind: "locked"; seconds: number }
  | { kind: "wrong"; message: string }
  | { kind: "error"; message: string; pinNotSet: boolean }
  | { kind: "aborted" };

export async function submitLogin(
  api: ApiClient,
  pin: string,
  signal?: AbortSignal,
): Promise<LoginResult> {
  if (pin.length < PIN_MIN) {
    return { kind: "wrong", message: `The PIN has at least ${PIN_MIN} digits.` };
  }
  try {
    const { token } = await api.loginPin(pin, { signal });
    return { kind: "ok", token };
  } catch (err) {
    if (isAbortError(err)) return { kind: "aborted" };
    if (err instanceof ApiError && err.code === "pin_locked") {
      return { kind: "locked", seconds: Math.max(1, err.retryAfterSeconds ?? 60) };
    }
    if (err instanceof ApiError && err.code === "pin_invalid") {
      return { kind: "wrong", message: `Wrong PIN (${err.message}).` };
    }
    if (err instanceof ApiError && err.code === "pin_not_set") {
      return { kind: "error", message: "No PIN is set yet.", pinNotSet: true };
    }
    return { kind: "error", message: failureMessage(err, "Sign-in"), pinNotSet: false };
  }
}
