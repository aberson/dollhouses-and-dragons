import { SeatAvatar } from "../../child/components/SeatHeader";
import type { ReactNode } from "react";
import { sessionImagePath } from "../../shared/api";
import { Picture } from "../components/PendingPictures";
import { useState } from "react";
import type { ApiClient } from "../../shared/api";
import type { ParentView, ShelfPicture } from "../../shared/types";
import { ChildMirror } from "./ChildMirror";

import { ShelfStrip } from "../components/ShelfStrip";
import { NewPicture } from "../components/PendingPictures";
import { ActiveTurns } from "./TurnOrderTab";
import { ButtonsUp } from "./ButtonsUp";

interface Props { replacement: ReactNode; editTurns: () => void; api: ApiClient; view: ParentView; onChanged: () => void }

export function NowBar({ api, view, onChanged, replacement, editTurns }: Props) {
  const { state } = view;
  const [pictures, setPictures] = useState<ShelfPicture[]>([]);
  const picture = pictures.find(p => p.shelf_id === state.main_image_id);
  const scene = state.scene.title.trim().toLowerCase();
  const mismatch = !!scene && picture?.title.trim().toLowerCase() !== scene;
  const match = mismatch ? pictures.find(p => p.title.trim().toLowerCase() === scene) : undefined;
  const [undoBusy, setUndoBusy] = useState(false);
  const [undoError, setUndoError] = useState("");
  async function undo(): Promise<void> {
    setUndoBusy(true);
    setUndoError("");
    try {
      await api.post(`/api/sessions/${view.session.id}/action-sets/${view.undo_action_set_id}/reopen`, {});
      onChanged();
    } catch (err) {
      setUndoError(err instanceof Error ? err.message : "Could not undo this round.");
      onChanged();
    } finally {
      setUndoBusy(false);
    }
  }
  const last = view.rounds[0];
  const actor = state.encounter?.order[state.encounter.index];
  const actorView = actor?.kind === "seat" ? view.child_views[actor.id]?.me ?? view.child_views.party?.party.find(p => p.seat === actor.id) : null;
  const name = (seat: string) => {
    const player = state.players.find(p => p.seat === seat);
    return player?.name ?? player?.label ?? (seat === "party" ? "Shared tablet" : seat);
  };
  return <section className="now-bar" aria-label="Now" data-testid="now-bar">
    <div><h2>On the children's {view.session.options.view_mode === "party" ? "screen" : "screens"}</h2><div className="mirror-row">
      {Object.entries(view.child_views).map(([seat, child]) =>
        <ChildMirror key={seat} api={api} seat={seat} view={child} connected={!!view.devices[seat]?.connected} />)}
    </div></div>
    <div><h2>Scene</h2><strong>{state.scene.title || "No scene yet"}</strong>
      <p>{state.activity.title}</p>
      <p>{picture && picture.title !== state.scene.title ? "Picture is still " : "Picture showing: "}
        {picture?.title ?? (state.main_image_id ? "Untitled picture" : "none")}</p>
      {state.main_image_id && !picture && <div className="current-thumb"><Picture api={api} path={sessionImagePath(view.campaign.id, view.session.id, state.main_image_id)} alt="The picture the children see" testId="parent-main-picture" /></div>}
      <div className="shelf-row"><NewPicture scene={state.scene} offerScene={mismatch && !match} api={api} sessionId={view.session.id} onChanged={onChanged} />
      <ShelfStrip onPictures={setPictures} api={api} campaignId={view.campaign.id} sessionId={view.session.id}
        matchingId={match?.shelf_id} sceneTitle={state.scene.title} mainImageId={state.main_image_id} version={state.version} onChanged={onChanged} /></div>
    </div>
    <div><h2>Buttons up</h2>
      {replacement}
      <ButtonsUp key={state.action_set?.id ?? "none"} api={api} sessionId={view.session.id}
        childViews={view.child_views} confirming={!!replacement} actionSet={state.action_set} players={state.players} viewMode={view.session.options.view_mode}
        onChanged={onChanged} />
      {last && <p>Just now: {last.prompt} &mdash; {last.outcome ||
        (last.result === "replaced" ? "Buttons replaced" : "Buttons taken down")}
        {view.undo_action_set_id === last.id && <button disabled={undoBusy} onClick={() => void undo()}>Undo</button>}</p>}
      {undoError && <p role="alert">{undoError}</p>}
    </div>
    <div><h2>Turn</h2><div className="current-turn">{actorView && <SeatAvatar api={api} seat={{ ...actorView, name: actorView.name ?? name(actorView.seat) }} size={30} testId="now-turn-face" />}<b>{actor ? (actor.kind === "seat" ? name(actor.id) : actor.id) : "No turns"}</b></div>
      <div>{actor ? <ActiveTurns api={api} state={state} sessionId={view.session.id} onChanged={onChanged} /> : <button onClick={editTurns}>Start turns</button>}</div>
      {last?.advanced && actor && <p>Now it is {actor.kind === "seat" ? name(actor.id) : actor.id}'s turn.</p>}
    </div>
  </section>;
}
