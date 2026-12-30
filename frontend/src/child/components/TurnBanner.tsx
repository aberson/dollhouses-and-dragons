import type { JSX } from "react";
import type { ChildView } from "../../shared/types";

export function TurnBanner({ turn }: { turn: NonNullable<ChildView["turn"]> }): JSX.Element {
  return <p role="status" style={{ textAlign: "center", fontWeight: 700, fontSize: 32 }}>
    {turn.mine ? "Your turn" : `${turn.current_name}'s turn`}
  </p>;
}
