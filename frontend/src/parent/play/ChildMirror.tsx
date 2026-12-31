import type { ApiClient } from "../../shared/api";
import type { ChildView } from "../../shared/types";
import { SeatAvatar } from "../../child/components/SeatHeader";
import { TurnBanner } from "../../child/components/TurnBanner";
import { Picture } from "../components/PendingPictures";

interface Props { api: ApiClient; seat: string; view: ChildView; connected: boolean }

export function ChildMirror({ api, seat, view, connected }: Props) {
  const people = view.me ? [view.me] : view.party;
  const buttons = view.action_set;
  return <section className="child-mirror" data-connected={connected} aria-label={`Tablet ${seat}`}>
    <strong className="mirror-name">{people.map(p => <SeatAvatar key={p.seat} api={api} seat={{ ...p, name: p.name ?? p.seat }} size={18} testId={`mirror-face-${p.seat}`} />)}
      {people.map(p => p.name ?? p.seat).join(", ") || "Shared tablet"}</strong>
    {!connected && <small>Not connected</small>}
    <div className="mirror-picture">
    {view.main_image_url && <Picture api={api} path={view.main_image_url}
      alt={view.scene_title} testId={`mirror-image-${seat}`} />}
    {view.scene_title && <span>{view.scene_title}</span>}
    </div>
    {buttons && <div><b>{buttons.prompt}</b>
      {buttons.choices.map((choice, i) => <span key={i} className="mirror-choice"
        data-picked={buttons.my_pick === i}>{choice}</span>)}
    </div>}
    <TurnBanner api={api} view={view} mirror />
  </section>;
}
