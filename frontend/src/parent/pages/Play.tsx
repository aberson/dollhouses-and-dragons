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

import { ApiError } from "../../shared/api";
import type { ApiClient } from "../../shared/api";
import { HeardTab, type useTranscript } from "../play/HeardTab";
import { NowBar } from "../play/NowBar";
import type { ParentView, ShelfPicture } from "../../shared/types";
import type { ShowButtons } from "../play/AskBox";
import { AskBox, seatName } from "../play/AskBox";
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
  const [replacement, setReplacement] = useState<{ show: ShowButtons; staleView?: ParentView } | null>(null);
  const [recent, setRecent] = useState<{ id: string; prompt: string; choices: string[] }[]>([]);
  const shown = state.action_set;
  useEffect(() => {
    if (shown) setRecent(previous => previous[0]?.id === shown.id ? previous :
      [{ id: shown.id, prompt: shown.prompt, choices: shown.choices }, ...previous].slice(0, 2));
  }, [shown]);
  const pickers = Object.keys(shown?.picks ?? {}).map(seat =>
    state.players.find(player => player.seat === seat)?.label ?? "Shared tablet");
  async function send(show: ShowButtons): Promise<void> {
    setReplacement(null);
    try {
      await show({ seen_action_set_id: shown?.id ?? null, seen_picks: pickers.length });
    } catch (err) {
      if (!(err instanceof ApiError && err.code === "picks_changed")) throw err;
      setReplacement({ show, staleView: view });
      onChanged();
    }
  }
  function confirmShow(show: ShowButtons): void {
    if (pickers.length) setReplacement({ show });
    else void send(show);
  }
  const current = state.encounter?.order[state.encounter.index];
  const currentSeat = current?.kind === "seat" ? current.id : "";
  const [override, selectSeat] = useState<string | null>(null);
  useEffect(() => { selectSeat(null); }, [currentSeat]);
  const forSeat = override ?? currentSeat;
  useEffect(() => { document.scrollingElement?.scrollTo?.(0, 0); }, []);
  return (
    <section data-testid="play-page" className="play-grid" aria-label="Play">
      <NowBar api={api} view={view} pictures={pictures} />
      <div className="play-main">
        {replacement && replacement.staleView !== view && <section role="alertdialog" aria-label="Replace buttons">
          <p>{pickers.length ? pickers.join(" and ") + " already picked. Replacing the buttons loses those picks." : "The buttons have changed."}</p>
          <button onClick={() => setReplacement(null)}>Keep the current buttons</button>
          <button onClick={() => void send(replacement.show)}>Replace anyway</button>
        </section>}
        <AskBox forSeat={forSeat} selectSeat={selectSeat} followsTurn={override === null} recent={recent} confirmShow={confirmShow} inEncounter={!!state.encounter}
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
        <SuggestionStrip forSeat={forSeat} confirmShow={confirmShow}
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
