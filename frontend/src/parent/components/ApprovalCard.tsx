// One parent-only suggestion, timed against the server's absolute expiry.
import { useEffect, useState } from "react";
import type { JSX } from "react";

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import type { Suggestion } from "../../shared/types";

import type { ConfirmShow, SeenButtons } from "../play/AskBox";

const ideaLabels = {
  npc: "Friend idea",
  enemy: "Silly enemy idea",
  action_set: "Buttons idea",
  scene: "Scene idea",
  activity: "Activity idea",
  character: "Character idea",
};

interface ApprovalCardProps {
  api: ApiClient;
  sessionId: string;
  card: Suggestion;
  confirmShow?: ConfirmShow;
  forSeat?: string;
  changeFirst?: (card: Suggestion) => string;
  onRemoved: (id: string, notice?: string) => void;
}

export function ApprovalCard({ api, sessionId, card, onRemoved, confirmShow, forSeat, changeFirst }: ApprovalCardProps): JSX.Element | null {
  const expires = Date.parse(card.expires_at);
  const [now, setNow] = useState(Date.now);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    function tick(): void {
      const time = Date.now();
      setNow(time);
      const left = expires - time;
      if (left > 0) timer = setTimeout(tick, left % 1000 || 1000);
    }
    tick();
    return () => clearTimeout(timer);
  }, [expires]);

  async function approve(seen?: SeenButtons): Promise<void> {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/sessions/${sessionId}/suggestions/${card.id}/approve`, seen ? { ...seen, for_seat: forSeat || null } : {});
      onRemoved(card.id);
    } catch (err) {
      if (err instanceof ApiError && err.code === "picks_changed") throw err;
      if (err instanceof ApiError && err.status === 410) {
        onRemoved(card.id, `${card.title} has expired.`);
      } else {
        setError(err instanceof Error ? err.message : "Could not approve suggestion.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function dismiss(): Promise<void> {
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/sessions/${sessionId}/suggestions/${card.id}/dismiss`, {});
      onRemoved(card.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not throw away this idea.");
    } finally {
      setBusy(false);
    }
  }

  const seconds = Math.ceil((expires - now) / 1000);
  if (!(seconds > 0)) return null;
  return (
    <article aria-label={card.title} className="tray-item idea-row" data-seconds-left={seconds}>
      <small>{ideaLabels[card.kind]}</small>
      <h3>{card.title}</h3>
      <p>{card.detail}</p>
      {card.choices && <ul>{card.choices.map((choice, index) => <li key={index}>{choice}</li>)}</ul>}
      <button type="button" disabled={busy} onClick={() => {
        if (card.kind === "action_set" && confirmShow) confirmShow(approve);
        else void approve();
      }}>
        {card.kind === "action_set" ? "Show buttons" : changeFirst ? "Use" : "Approve " + card.title}
      </button>
      {changeFirst && <>
        <button disabled={busy} onClick={() => setError(changeFirst(card))}>Change first</button>
        <button disabled={busy} onClick={() => void dismiss()}>Throw away</button>
      </>}
      {error && <p role="alert">{error}</p>}
    </article>
  );
}
