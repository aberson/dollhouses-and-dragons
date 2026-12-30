// The top of a shared (party) screen: every seat with its avatar placeholder and name.

import type { JSX } from "react";

import type { ChildSeat } from "../../shared/types";
import type { ApiClient } from "../../shared/api";
import { SeatAvatar } from "./SeatHeader";

export interface PartyHeaderProps {
  api: ApiClient;
  seats: ChildSeat[];
}

export function PartyHeader(props: PartyHeaderProps): JSX.Element {
  const { seats } = props;
  return (
    <header
      data-testid="party-header"
      style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", gap: 24, padding: 12 }}
    >
      {seats.length === 0 && <p style={{ fontSize: 28 }}>Waiting for players</p>}
      {seats.map((seat) => (
        <div
          key={seat.seat}
          data-testid={`party-seat-${seat.seat}`}
          style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 8 }}
        >
          <SeatAvatar key={seat.avatar_url} api={props.api} seat={seat} size={80} testId={`party-avatar-${seat.seat}`} />
          <span data-testid={`party-name-${seat.seat}`} style={{ fontSize: 28 }}>
            {seat.name ?? "Waiting for a name"}
          </span>
        </div>
      ))}
    </header>
  );
}
