// Pairing codes in the lobby: a code per seat (one device per child) or one code for the shared
// party screen, each with its expiry time, and which seats are already paired.
// POST /api/auth/pairing-codes {seat} -> {code, expires_at}. A code is single use and lasts five
// minutes; asking again replaces the seat's unused code.

import { useState } from "react";
import type { JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { PairingCode } from "../../shared/types";

export const PARTY_SEAT = "party";

export interface PairingCodesProps {
  api: ApiClient;
  seat: string;
  paired: boolean;
  connected: boolean;
}

// "HH:MM" in the browser's local time for an ISO timestamp.
export function formatExpiry(iso: string): string {
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return iso;
  const hh = String(when.getHours()).padStart(2, "0");
  const mm = String(when.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

export function PairingCodes({ api, seat, paired, connected }: PairingCodesProps): JSX.Element {
  const [code, setCode] = useState<PairingCode>();
  const [error, setError] = useState<string | null>(null);

  async function getCode(): Promise<void> {
    setError(null);
    try {
      setCode(await api.post<PairingCode>("/api/auth/pairing-codes", { seat }));
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Could not get a code.");
    }
  }

  return (
    <section className="pair-device" data-testid={`pairing-${seat}`}>
      <span className="connection" data-connected={connected} data-testid={`pairing-state-${seat}`}>
        {connected ? "Connected" : "Not connected"}
      </span>
      <small data-testid={`paired-${seat}`}>{paired ? "Device paired" : "No device paired"}</small>
      <button type="button" onClick={() => void getCode()}>{code ? "New code" : "Show code"}</button>
      {code && <div className="code-line">
        <strong data-testid={`code-${seat}`}>{code.code}</strong>
        <small data-testid={`code-expiry-${seat}`}>until {formatExpiry(code.expires_at)}</small>
      </div>}
      {error && <p role="alert" data-testid="pairing-error">{error}</p>}
    </section>
  );
}
