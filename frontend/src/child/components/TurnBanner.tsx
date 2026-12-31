import { useEffect, useRef } from "react";
import type { ApiClient } from "../../shared/api";
import type { ChildView } from "../../shared/types";
import { speak } from "../tts";
import { CHILD_VOICE } from "./ActionButtons";
import { SeatAvatar } from "./SeatHeader";

interface Props {
  api: ApiClient;
  view: ChildView;
  mirror?: boolean;
}

export function TurnBanner({ api, view, mirror = false }: Props) {
  const turn = view.turn;
  const mine = !!turn?.mine;
  const announced = useRef(false);
  useEffect(() => {
    if (mine && !mirror && !announced.current) void speak("Your turn", CHILD_VOICE).catch(() => {});
    announced.current = mine;
  }, [mine, mirror]);
  if (!turn) return null;
  const actor = mine ? view.me : view.party.find(player => player.seat === turn.party_seat);
  const size = mirror ? 24 : 52;
  return <div role="status" data-testid="turn-banner" data-mine={mine}
    style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 8,
      borderRadius: 12, padding: mirror ? 3 : 12, fontSize: mirror ? 12 : mine ? 32 : 24,
      fontWeight: mine ? 700 : 500, background: mine ? "#7b5ea7" : "#f7f3fa", color: mine ? "white" : "#463d66" }}>
    {actor ? <SeatAvatar api={api} seat={actor} size={size} testId="turn-avatar" /> :
      <span aria-hidden="true" data-testid="turn-seat-icon">&#128100;</span>}
    <span>{mine ? "Your turn" : `${turn.current_name}'s turn`}</span>
  </div>;
}
