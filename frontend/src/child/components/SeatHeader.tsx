// Show an approved avatar beside the character name, or initials while waiting.

import type { JSX } from "react";

import { useObjectUrl } from "../../shared/useObjectUrl";
import type { ApiClient } from "../../shared/api";
import type { ChildSeat } from "../../shared/types";

// Up to two capital letters from the name's words; "?" while the seat has no character yet.
export function initials(name: string | null): string {
  if (name === null) return "?";
  const words = name.split(/\s+/).filter((w) => /[\p{L}\p{N}]/u.test(w));
  const letters = words
    .slice(0, 2)
    .map((w) => [...w].find((ch) => /[\p{L}\p{N}]/u.test(ch)) ?? "")
    .join("");
  return letters === "" ? "?" : letters.toLocaleUpperCase();
}

export interface AvatarProps {
  api: ApiClient;
  seat: ChildSeat;
  size: number;
  testId: string;
}

export function SeatAvatar(props: AvatarProps): JSX.Element {
  const { api, seat, size, testId } = props;
  const { url } = useObjectUrl(api, seat.avatar_url);
  const name = seat.name;
  if (url) {
    return <img src={url} alt={name ?? "Avatar"} width={size} height={size}
      style={{ borderRadius: "50%", objectFit: "cover" }} data-testid={testId} />;
  }
  return (
    <div
      data-testid={testId}
      aria-hidden="true"
      style={{
        width: size,
        height: size,
        borderRadius: "50%",
        background: "#7b5ea7",
        color: "white",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        fontSize: size * 0.4,
        fontWeight: 700,
        flex: "none",
      }}
    >
      {initials(name)}
    </div>
  );
}

export interface SeatHeaderProps {
  api: ApiClient;
  seat: ChildSeat;
}

export function SeatHeader(props: SeatHeaderProps): JSX.Element {
  const { seat } = props;
  return (
    <header
      data-testid="seat-header"
      style={{
        display: "grid",
        gridTemplateColumns: "1fr auto 1fr",
        alignItems: "center",
        padding: 12,
      }}
    >
      <SeatAvatar key={seat.avatar_url} api={props.api} seat={seat} size={96} testId="seat-avatar" />
      <h1 data-testid="seat-name" style={{ fontSize: 40, margin: 0, textAlign: "center" }}>
        {seat.name ?? "Waiting for a name"}
      </h1>
      <span />
    </header>
  );
}
