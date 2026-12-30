// Pairing codes in the lobby: a code per seat (one device per child) or one code for the shared
// party screen, each with its expiry time, and which seats are already paired.
// POST /api/auth/pairing-codes {seat} -> {code, expires_at}. A code is single use and lasts five
// minutes; asking again replaces the seat's unused code.

import { useState } from "react";
import type { JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { PairingCode, Player, ViewMode } from "../../shared/types";

export const PARTY_SEAT = "party";

export interface PairingCodesProps {
  api: ApiClient;
  viewMode: ViewMode;
  players: Player[];
  pairedSeats: string[];
}

// "HH:MM" in the browser's local time for an ISO timestamp.
export function formatExpiry(iso: string): string {
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return iso;
  const hh = String(when.getHours()).padStart(2, "0");
  const mm = String(when.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

interface Row {
  seat: string;
  title: string;
}

export function PairingCodes(props: PairingCodesProps): JSX.Element {
  const { api, viewMode, players, pairedSeats } = props;
  const [codes, setCodes] = useState<Record<string, PairingCode>>({});
  const [error, setError] = useState<string | null>(null);

  const rows: Row[] =
    viewMode === "party"
      ? [{ seat: PARTY_SEAT, title: "Shared screen" }]
      : players.map((p) => ({ seat: p.seat, title: `${p.seat}: ${p.label}` }));

  async function getCode(seat: string): Promise<void> {
    setError(null);
    try {
      const code = await api.post<PairingCode>("/api/auth/pairing-codes", { seat });
      setCodes((prev) => ({ ...prev, [seat]: code }));
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "no code");
    }
  }

  return (
    <section data-testid="pairing-codes" style={{ marginTop: 24 }}>
      <h2 style={{ fontSize: 18 }}>Pair devices</h2>
      <p>
        On each {viewMode === "party" ? "shared screen" : "child's device"}, open the child page
        and type the code.
      </p>
      {rows.length === 0 && <p>Add a player first.</p>}
      <ul style={{ listStyle: "none", padding: 0 }}>
        {rows.map((row) => {
          const code = codes[row.seat];
          const paired = pairedSeats.includes(row.seat);
          return (
            <li key={row.seat} data-testid={`pairing-${row.seat}`} style={{ marginBottom: 8 }}>
              <strong>{row.title}</strong>{" "}
              <span data-testid={`pairing-state-${row.seat}`}>
                {paired ? "(paired)" : "(not paired)"}
              </span>{" "}
              <button type="button" onClick={() => void getCode(row.seat)}>
                {code === undefined ? "Show code" : "New code"}
              </button>
              {code !== undefined && (
                <span style={{ marginLeft: 8 }}>
                  Code{" "}
                  <span data-testid={`code-${row.seat}`} style={{ fontSize: 28, fontWeight: 700 }}>
                    {code.code}
                  </span>{" "}
                  <span data-testid={`code-expiry-${row.seat}`}>
                    until {formatExpiry(code.expires_at)}
                  </span>
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {error !== null && (
        <p role="alert" data-testid="pairing-error" style={{ color: "#c0392b" }}>
          {error}
        </p>
      )}
    </section>
  );
}
