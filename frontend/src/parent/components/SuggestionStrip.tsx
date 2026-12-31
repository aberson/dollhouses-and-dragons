// Cards arrive in release order. Keep a refusal notice visible after its card disappears.
import { useState } from "react";
import type { JSX } from "react";

import type { ApiClient } from "../../shared/api";
import type { Suggestion } from "../../shared/types";
import { ApprovalCard } from "./ApprovalCard";

import type { ConfirmShow } from "../play/AskBox";

interface SuggestionStripProps {
  api: ApiClient;
  sessionId: string;
  suggestions: Suggestion[];
  confirmShow?: ConfirmShow;
  forSeat?: string;
  changeFirst?: (card: Suggestion) => string;
  onChanged: () => void;
}

export function SuggestionStrip(props: SuggestionStripProps): JSX.Element {
  const { api, sessionId, suggestions, onChanged } = props;
  const [removed, setRemoved] = useState<string[]>([]);
  const [notice, setNotice] = useState("");

  function remove(id: string, message = ""): void {
    setRemoved((ids) => [...ids, id]);
    setNotice(message);
    onChanged();
  }

  return (
    <div aria-label="Suggestion cards">
      {notice && <p role="status">{notice}</p>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        {suggestions.filter((card) => !removed.includes(card.id)).map((card) => (
          <ApprovalCard changeFirst={props.changeFirst} forSeat={props.forSeat} confirmShow={props.confirmShow} key={card.id} api={api} sessionId={sessionId} card={card} onRemoved={remove} />
        ))}
      </div>
    </div>
  );
}
