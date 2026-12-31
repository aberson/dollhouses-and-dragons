import type { ApiClient } from "../../shared/api";
import type { ChildView } from "../../shared/types";
import { TurnBanner } from "../../child/components/TurnBanner";
import { Picture } from "../components/PendingPictures";

interface Props { api: ApiClient; seat: string; view: ChildView; connected: boolean }

export function ChildMirror({ api, seat, view, connected }: Props) {
  const people = view.me ? [view.me] : view.party;
  const buttons = view.action_set;
  return <section className="child-mirror" aria-label={`Tablet ${seat}`}>
    {!connected && <small>Not connected</small>}
    <strong>{people.map(p => p.name ?? p.seat).join(", ") || "Shared tablet"}</strong>
    {view.main_image_url && <Picture api={api} path={view.main_image_url}
      alt={view.scene_title} testId={`mirror-image-${seat}`} />}
    {view.scene_title && <span>{view.scene_title}</span>}
    {buttons && <div><b>{buttons.prompt}</b>
      {buttons.choices.map((choice, i) => <span key={i} className="mirror-choice"
        data-picked={buttons.my_pick === i}>{choice}</span>)}
    </div>}
    <TurnBanner api={api} view={view} mirror />
  </section>;
}
