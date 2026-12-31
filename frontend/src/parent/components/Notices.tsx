// Notices on the parent page: messages from the `notices` WebSocket topic (a picture that could
// not be made, pairing codes cancelled, later microphone and text problems). The newest few are
// kept; each can be dismissed. Play goes on whatever they say.

import type { JSX } from "react";

import { NOTICE_LEVELS, NOTICE_SOURCES } from "../../shared/types";
import type { NoticePayload } from "../../shared/types";

export const MAX_NOTICES = 5;

export interface NoticeItem extends NoticePayload {
  id: number;
  count?: number;
}

// A `notices` payload as sent by the server, or null when it is not one.
export function parseNotice(payload: Record<string, unknown>): NoticePayload | null {
  const { level, source, message } = payload;
  if (
    typeof level !== "string" ||
    typeof source !== "string" ||
    typeof message !== "string" ||
    !(NOTICE_LEVELS as readonly string[]).includes(level) ||
    !(NOTICE_SOURCES as readonly string[]).includes(source)
  ) {
    return null;
  }
  return { level, source, message } as NoticePayload;
}

// The list with `notice` added, newest last, at most MAX_NOTICES.
export function addNotice(list: NoticeItem[], notice: NoticeItem): NoticeItem[] {
  const same = list.find(item => item.message === notice.message && item.source === notice.source &&
    item.level === notice.level);
  if (!same) return [...list, notice].slice(-MAX_NOTICES);
  return [...list.filter(item => item.id !== same.id), { ...same, count: (same.count ?? 1) + 1 }];
}

export interface NoticesProps {
  notices: NoticeItem[];
  onDismiss: (id: number) => void;
}

export function Notices(props: NoticesProps): JSX.Element | null {
  const { notices, onDismiss } = props;
  if (notices.length === 0) return null;
  return (
    <ul
      data-testid="notices"
      role="status"
      style={{ listStyle: "none", padding: 0, margin: "8px auto", maxWidth: 1100 }}
    >
      {notices.map((n) => (
        <li
          key={n.id}
          data-testid="notice"
          data-level={n.level}
          data-source={n.source}
          style={{
            background: n.level === "warn" ? "#fff4e5" : "#eef6ff",
            border: "1px solid #ddd",
            borderRadius: 6,
            padding: "6px 10px",
            marginBottom: 4,
            display: "flex",
            justifyContent: "space-between",
            gap: 8,
          }}
        >
          <span>{n.message}{n.count && <strong> ({n.count})</strong>}</span>
          <button type="button" aria-label="Dismiss notice" onClick={() => onDismiss(n.id)}>
            Dismiss
          </button>
        </li>
      ))}
    </ul>
  );
}
