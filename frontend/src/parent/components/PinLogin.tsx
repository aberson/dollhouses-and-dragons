// Parent PIN sign-in: POST /api/auth/pin/login {pin}.
// Adapted from the toybox project (MIT), same author.
// A wrong PIN shows the server's message; after too many wrong PINs the server answers 423 with
// Retry-After and the form stays disabled while a countdown runs.

import type { JSX } from "react";
import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiClient } from "../../shared/api";
import { PIN_MAX, digitsOnly, formatCountdown, submitLogin } from "./pinForm";

export interface PinLoginProps {
  api: ApiClient;
  onSuccess: (token: string) => void;
  // The server says no PIN exists (it was reset): show the setup screen instead.
  onPinNotSet?: () => void;
}

export function PinLogin(props: PinLoginProps): JSX.Element {
  const { api, onSuccess, onPinNotSet } = props;
  const [pin, setPin] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [lockSecondsRemaining, setLockSecondsRemaining] = useState(0);

  const aborterRef = useRef<AbortController | null>(null);
  useEffect(() => {
    const aborter = new AbortController();
    aborterRef.current = aborter;
    return () => {
      aborter.abort();
      if (aborterRef.current === aborter) aborterRef.current = null;
    };
  }, []);

  // Tick the countdown while locked; re-enable the form when it reaches zero.
  useEffect(() => {
    if (lockSecondsRemaining <= 0) return;
    const id = window.setInterval(() => {
      setLockSecondsRemaining((prev) => {
        if (prev <= 1) {
          setFormError(null);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [lockSecondsRemaining]);

  const locked = lockSecondsRemaining > 0;

  const submit = useCallback(async (): Promise<void> => {
    if (locked) return;
    setSubmitting(true);
    setFormError(null);
    try {
      const result = await submitLogin(api, pin, aborterRef.current?.signal);
      switch (result.kind) {
        case "ok":
          onSuccess(result.token);
          return;
        case "locked":
          setLockSecondsRemaining(result.seconds);
          setPin("");
          return;
        case "wrong":
          setFormError(result.message);
          setPin("");
          return;
        case "error":
          setFormError(result.message);
          if (result.pinNotSet && onPinNotSet !== undefined) onPinNotSet();
          return;
        case "aborted":
          return;
      }
    } finally {
      setSubmitting(false);
    }
  }, [api, locked, onPinNotSet, onSuccess, pin]);

  return (
    <section data-testid="pin-login" style={{ maxWidth: 360, margin: "32px auto", padding: 16 }}>
      <h1 style={{ fontSize: 20 }}>Enter parent PIN</h1>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <div style={{ marginBottom: 12 }}>
          <label htmlFor="pin-login-pin" style={{ display: "block" }}>
            PIN
          </label>
          <input
            id="pin-login-pin"
            data-testid="pin-login-pin-input"
            type="password"
            inputMode="numeric"
            autoComplete="current-password"
            pattern="[0-9]*"
            maxLength={PIN_MAX}
            value={pin}
            onChange={(e) => setPin(digitsOnly(e.target.value))}
            disabled={submitting || locked}
          />
        </div>
        {locked && (
          <div
            data-testid="pin-login-countdown"
            role="status"
            style={{ color: "#c0392b", fontSize: 13, marginBottom: 8 }}
          >
            Too many wrong PINs. Try again in {formatCountdown(lockSecondsRemaining)}.
          </div>
        )}
        {!locked && formError !== null && (
          <div
            data-testid="pin-login-form-error"
            role="alert"
            style={{ color: "#c0392b", fontSize: 13, marginBottom: 8 }}
          >
            {formError}
          </div>
        )}
        <button type="submit" data-testid="pin-login-submit" disabled={submitting || locked}>
          {submitting ? "Signing in..." : "Sign in"}
        </button>
      </form>
    </section>
  );
}
