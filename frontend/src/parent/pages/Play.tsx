// Play page: run the session by hand. The state panel (with the adventure seed) sets the scene,
// the activity and the cast; the action set editor shows buttons to everyone or to one seat; the
// picks panel shows each seat's pick and resolves the action. The pictures panel asks for a
// picture ("Picture now") and approves or rejects the pictures that arrive. Every change re-reads
// the parent view (onChanged); the session.state signal does the same for changes made elsewhere,
// such as a child's pick or a finished picture.

import { PregenerateBox } from "../components/PregenerateBox";
import { ShelfStrip } from "../components/ShelfStrip";
import { useEffect, useState } from "react";
import type { JSX, ReactNode } from "react";

import type { ApiClient } from "../../shared/api";
import { HeardTab, type useTranscript } from "../play/HeardTab";
import { NowBar } from "../play/NowBar";
import type { ParentView, ShelfPicture } from "../../shared/types";
import { ActionSetEditor, seatName } from "../components/ActionSetEditor";
import { TurnOrderTab } from "../play/TurnOrderTab";
import { PendingPictures } from "../components/PendingPictures";
import { PicksPanel } from "../components/PicksPanel";
import { StoryTab } from "../play/StoryTab";
import { SteerBox } from "../components/SteerBox";
import { SuggestionStrip } from "../components/SuggestionStrip";

export interface PlayProps {
  api: ApiClient;
  view: ParentView;
  onChanged: () => void;
  notices?: ReactNode;
  heard: ReturnType<typeof useTranscript>;
}

export function Play(props: PlayProps): JSX.Element {
  const { api, view, onChanged } = props;
  const { campaign, session, state } = view;
  const [tab, setTab] = useState("Story");
  const [pictures, setPictures] = useState<ShelfPicture[]>([]);
  const current = state.encounter?.order[state.encounter.index];
  useEffect(() => { document.scrollingElement?.scrollTo?.(0, 0); }, []);
  return (
    <section data-testid="play-page" className="play-grid" aria-label="Play">
      <NowBar api={api} view={view} pictures={pictures} />
      <div className="play-main">
        <ActionSetEditor
          currentSeat={current?.kind === "seat" ? current.id : undefined}
          api={api}
          sessionId={session.id}
          players={state.players}
          replacing={state.action_set !== null}
          onChanged={onChanged}
        />
        {/* Keyed by set, so an outcome typed for one set is not sent for its replacement. */}
        <PicksPanel
          key={state.action_set?.id ?? "none"}
          api={api}
          sessionId={session.id}
          actionSet={state.action_set}
          players={state.players}
          viewMode={session.options.view_mode}
          onChanged={onChanged}
        />
        <div role="tablist" aria-label="Play tools">
          {["Story", "Turn order", "What I heard"].map(t =>
            <button role="tab" key={t} aria-selected={t === tab} onClick={() => setTab(t)}>{t}</button>)}
        </div>
        <div role="tabpanel" aria-label="Story" hidden={tab !== "Story"}><StoryTab
          api={api}
          sessionId={session.id}
          state={state}
          seed={session.options.seed}
          onChanged={onChanged}
        />
        </div>
        <div role="tabpanel" aria-label="Turn order" hidden={tab !== "Turn order"}>
          <TurnOrderTab api={api} sessionId={session.id} state={state} onChanged={onChanged} />
        </div>
        <div role="tabpanel" aria-label="What I heard" hidden={tab !== "What I heard"}>
          {session.options.whisper ? <HeardTab transcript={props.heard} /> : <p>Microphone off</p>}
        </div>
      </div>
      <aside className="play-tray" aria-label="Waiting for you">
        <h2>Waiting for you</h2>
        {props.notices}
        <SuggestionStrip
          api={api}
          sessionId={session.id}
          suggestions={view.suggestions.filter((card) => card.kind !== "character")}
          onChanged={onChanged}
        />
        <SteerBox api={api} sessionId={session.id} />
        <ShelfStrip onPictures={setPictures} api={api} campaignId={campaign.id} sessionId={session.id} sceneTitle={state.scene.title} version={state.version} onChanged={onChanged} />
        <PregenerateBox api={api} campaignId={campaign.id} sessionId={session.id} pending={state.pending_images} onChanged={onChanged} />
        <PendingPictures
          api={api}
          campaignId={campaign.id}
          sessionId={session.id}
          pending={state.pending_images.filter((image) => image.purpose !== "shelf")}
          openJobs={state.open_jobs.length}
          mainImageId={state.main_image_id}
          onChanged={onChanged}
        />
        <ul
          data-testid="play-players"
          style={{ display: "flex", gap: 16, listStyle: "none", padding: 0 }}
        >
          {state.players.map((p) => (
            <li key={p.seat}>{seatName(p)}</li>
          ))}
        </ul>
      </aside>
    </section>
  );
}
