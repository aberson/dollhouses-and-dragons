// Pairing screen on a child device: type the 4-digit code the parent page shows.
// POST /api/auth/pair {code} -> {token, seat}. Wrong codes and lockouts are shown in plain words,
// with large digits and a large button (young children on tablets).

import { useEffect, useState } from "react";
import type { FormEvent, JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { PairResponse } from "../../shared/types";

export const CODE_LENGTH = 4;

export function codeDigits(raw: string): string {
  return raw.replace(/[^0-9]/g, "").slice(0, CODE_LENGTH);
}

function minutesText(seconds: number): string {
  const minutes = Math.max(1, Math.ceil(seconds / 60));
  return minutes === 1 ? "1 minute" : `${minutes} minutes`;
}

// What to tell the person holding the device for a refused code.
export function pairErrorText(err: unknown): string {
  if (!(err instanceof ApiError)) {
    return "Could not reach the game. Check the device is on the home network.";
  }
  const wait = err.retryAfterSeconds;
  switch (err.code) {
    case "pair_code_invalid":
      return "That code did not work. Check the numbers, or ask for a new code.";
    case "pair_locked":
      return `Too many wrong codes. Wait ${minutesText(wait ?? 60)}, then try again.`;
    case "pair_rate_limited":
      return `Too many wrong codes on this network. Wait ${minutesText(wait ?? 60)}.`;
    case "pair_codes_cancelled":
      return "The codes were cancelled. Ask for a new code.";
    default:
      return err.message;
  }
}

export interface PairScreenProps {
  api: ApiClient;
  onPaired: (token: string) => void;
}

const big = { fontSize: 40, padding: "12px 20px", minHeight: 72 } as const;

export function PairScreen(props: PairScreenProps): JSX.Element {
  const { api, onPaired } = props;
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [lockedSeconds, setLockedSeconds] = useState(0);
  const [busy, setBusy] = useState(false);

  // Count a lockout down; the button comes back when it ends.
  useEffect(() => {
    if (lockedSeconds <= 0) return;
    const id = window.setInterval(() => setLockedSeconds((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearInterval(id);
  }, [lockedSeconds]);

  const locked = lockedSeconds > 0;

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (code.length !== CODE_LENGTH || locked) return;
    setBusy(true);
    setError(null);
    try {
      const paired = await api.post<PairResponse>("/api/auth/pair", { code });
      onPaired(paired.token);
    } catch (err) {
      setError(pairErrorText(err));
      setCode("");
      if (err instanceof ApiError && (err.status === 423 || err.status === 429)) {
        setLockedSeconds(err.retryAfterSeconds ?? 60);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      data-testid="pair-screen"
      style={{ maxWidth: 480, margin: "48px auto", padding: 16, textAlign: "center" }}
    >
      <h1 style={{ fontSize: 32 }}>Type the code</h1>
      <form onSubmit={(e) => void submit(e)}>
        <label htmlFor="pair-code" style={{ display: "block", fontSize: 20, marginBottom: 12 }}>
          The code is on the grown-up&apos;s screen
        </label>
        <input
          id="pair-code"
          data-testid="pair-code-input"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9]*"
          maxLength={CODE_LENGTH}
          value={code}
          onChange={(e) => setCode(codeDigits(e.target.value))}
          disabled={busy || locked}
          style={{ ...big, width: "6ch", textAlign: "center", letterSpacing: "0.3em" }}
        />
        <div style={{ marginTop: 24 }}>
          <button
            type="submit"
            data-testid="pair-submit"
            disabled={busy || locked || code.length !== CODE_LENGTH}
            style={{ ...big, fontSize: 32, minWidth: 200 }}
          >
            Go
          </button>
        </div>
      </form>
      {error !== null && (
        <p role="alert" data-testid="pair-error" style={{ fontSize: 22, color: "#c0392b" }}>
          {error}
        </p>
      )}
    </section>
  );
}
