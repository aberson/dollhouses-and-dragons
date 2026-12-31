import type { ApiClient } from "../../shared/api";
import type { ParentView, ShelfPicture } from "../../shared/types";
import { ChildMirror } from "./ChildMirror";

interface Props { api: ApiClient; view: ParentView; pictures: ShelfPicture[] }

export function NowBar({ api, view, pictures }: Props) {
  const { state } = view;
  const picture = pictures.find(p => p.shelf_id === state.main_image_id);
  const actor = state.encounter?.order[state.encounter.index];
  const name = (seat: string) => {
    const player = state.players.find(p => p.seat === seat);
    return player?.name ?? player?.label ?? (seat === "party" ? "Shared tablet" : seat);
  };
  return <section className="now-bar" aria-label="Now" data-testid="now-bar">
    <div><h2>On the tablets</h2><div className="mirror-row">
      {Object.entries(view.child_views).map(([seat, child]) =>
        <ChildMirror key={seat} api={api} seat={seat} view={child} />)}
    </div></div>
    <div><h2>Scene</h2><strong>{state.scene.title || "No scene yet"}</strong>
      <p>{state.activity.title}</p>
      <p>{picture && picture.title !== state.scene.title ? "Picture is still " : "Picture showing: "}
        {picture?.title ?? (state.main_image_id ? "Untitled picture" : "none")}</p>
    </div>
    <div><h2>Buttons up</h2><strong>{state.action_set?.prompt ?? "No buttons up"}</strong>
      {state.action_set && <ul>{state.action_set.choices.map((choice, i) =>
        <li key={i}>{choice} {Object.entries(state.action_set!.picks)
          .filter(([, index]) => i === index).map(([seat]) => name(seat)).join(", ")}</li>)}</ul>}
    </div>
    <div><h2>Turn</h2>{actor ? (actor.kind === "seat" ? name(actor.id) : actor.id) : "Free play"}</div>
  </section>;
}
