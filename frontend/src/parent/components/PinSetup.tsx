// First-run PIN setup. Adapted from the toybox project (MIT), same author.
// Two digits-only fields; only the PIN
// is sent (POST /api/auth/pin/setup {pin}). The backend accepts setup only from the host itself
// and only while no PIN exists. On success the returned parent token is handed up so the app
// goes straight to the signed-in page.

import type { JSX } from "react";
import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiClient } from "../../shared/api";
import { PIN_MAX, PIN_MIN, digitsOnly, submitSetup } from "./pinForm";

export interface PinSetupProps {
  api: ApiClient;
  onSuccess: (token: string) => void;
  // A PIN was set elsewhere in the meantime: show the sign-in screen instead.
  onPinAlreadySet?: () => void;
}

export function PinSetup(props: PinSetupProps): JSX.Element {
  const { api, onSuccess, onPinAlreadySet } = props;
  const [pin, setPin] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  // One AbortController per mount (created in an effect so StrictMode's double mount gets a
  // fresh one).
  const aborterRef = useRef<AbortController | null>(null);
  useEffect(() => {
    const aborter = new AbortController();
    aborterRef.current = aborter;
    return () => {
      aborter.abort();
      if (aborterRef.current === aborter) aborterRef.current = null;
    };
  }, []);

  const submit = useCallback(async (): Promise<void> => {
    setFormError(null);
    setFieldErrors({});
    setSubmitting(true);
    try {
      const result = await submitSetup(api, pin, confirm, aborterRef.current?.signal);
      switch (result.kind) {
        case "ok":
          onSuccess(result.token);
          return;
        case "field":
          setFieldErrors({ [result.field]: result.message });
          return;
        case "error":
          setFormError(result.message);
          if (result.pinAlreadySet && onPinAlreadySet !== undefined) onPinAlreadySet();
          return;
        case "aborted":
          return;
      }
    } finally {
      setSubmitting(false);
    }
  }, [api, confirm, onPinAlreadySet, onSuccess, pin]);

  return (
    <section data-testid="pin-setup" style={{ maxWidth: 360, margin: "32px auto", padding: 16 }}>
      <h1 style={{ fontSize: 20 }}>Set parent PIN</h1>
      <p style={{ fontSize: 13, color: "#444" }}>
        Choose a {PIN_MIN}-{PIN_MAX} digit PIN. You will need it every time you open the parent
        page.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <div style={{ marginBottom: 12 }}>
          <label htmlFor="pin-setup-pin" style={{ display: "block" }}>
            PIN
          </label>
          <input
            id="pin-setup-pin"
            data-testid="pin-setup-pin-input"
            type="password"
            inputMode="numeric"
            autoComplete="new-password"
            pattern="[0-9]*"
            maxLength={PIN_MAX}
            value={pin}
            onChange={(e) => setPin(digitsOnly(e.target.value))}
            disabled={submitting}
          />
          {fieldErrors["pin"] !== undefined && (
            <div data-testid="pin-setup-pin-error" style={{ color: "#c0392b", fontSize: 12 }}>
              {fieldErrors["pin"]}
            </div>
          )}
        </div>
        <div style={{ marginBottom: 12 }}>
          <label htmlFor="pin-setup-confirm" style={{ display: "block" }}>
            Confirm PIN
          </label>
          <input
            id="pin-setup-confirm"
            data-testid="pin-setup-confirm-input"
            type="password"
            inputMode="numeric"
            autoComplete="new-password"
            pattern="[0-9]*"
            maxLength={PIN_MAX}
            value={confirm}
            onChange={(e) => setConfirm(digitsOnly(e.target.value))}
            disabled={submitting}
          />
          {fieldErrors["confirm"] !== undefined && (
            <div data-testid="pin-setup-confirm-error" style={{ color: "#c0392b", fontSize: 12 }}>
              {fieldErrors["confirm"]}
            </div>
          )}
        </div>
        {formError !== null && (
          <div
            data-testid="pin-setup-form-error"
            role="alert"
            style={{ color: "#c0392b", fontSize: 13, marginBottom: 8 }}
          >
            {formError}
          </div>
        )}
        <button type="submit" data-testid="pin-setup-submit" disabled={submitting}>
          {submitting ? "Saving..." : "Save PIN"}
        </button>
      </form>
    </section>
  );
}
