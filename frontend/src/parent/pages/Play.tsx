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
import type { ParentView, ShelfPicture, Suggestion } from "../../shared/types";
import type { ShowButtons } from "../play/AskBox";
import { AskBox, seatName } from "../play/AskBox";
import { TurnOrderTab } from "../play/TurnOrderTab";
import { PendingPictures } from "../components/PendingPictures";
import { StoryTab } from "../play/StoryTab";
import { WaitingTray } from "../play/WaitingTray";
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
  const [draft, setDraft] = useState<Suggestion | null>(null);
  const [composerDirty, setComposerDirty] = useState(false);
  function changeFirst(card: Suggestion): string {
    if (card.kind === "action_set" && composerDirty) return "Finish or clear the question already typed first.";
    setDraft(card);
    if (card.kind !== "action_set") setTab("Story");
    return "";
  }
  const [tab, setTab] = useState("Story");
  const [pictures, setPictures] = useState<ShelfPicture[]>([]);
  const [replacement, setReplacement] = useState<{ show: ShowButtons; staleView?: ParentView } | null>(null);
  const recent = view.rounds.slice(0, 2);
  const shown = state.action_set;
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
      <NowBar api={api} view={view} pictures={pictures} onChanged={onChanged} />
      <div className="play-main">
        {replacement && replacement.staleView !== view && <section role="alertdialog" aria-label="Replace buttons">
          <p>{pickers.length ? pickers.join(" and ") + " already picked. Replacing the buttons loses those picks." : "The buttons have changed."}</p>
          <button onClick={() => setReplacement(null)}>Keep the current buttons</button>
          <button onClick={() => void send(replacement.show)}>Replace anyway</button>
        </section>}
        <AskBox draft={draft?.kind === "action_set" ? draft : null} onDirty={setComposerDirty}
          clearDraft={() => setDraft(null)} forSeat={forSeat} selectSeat={selectSeat} followsTurn={override === null} recent={recent} confirmShow={confirmShow} inEncounter={!!state.encounter}
          currentSeat={current?.kind === "seat" ? current.id : undefined}
          api={api}
          sessionId={session.id}
          players={state.players}
          replacing={state.action_set !== null}
          onChanged={onChanged}
        />
        <div role="tablist" aria-label="Play tools">
          {["Story", "Turn order", "What I heard"].map(t =>
            <button role="tab" key={t} aria-selected={t === tab} onClick={() => setTab(t)}>{t}</button>)}
        </div>
        <div role="tabpanel" aria-label="Story" hidden={tab !== "Story"}><StoryTab draft={draft} clearDraft={() => setDraft(null)}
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
      <WaitingTray api={api} view={view}>
        {props.notices}
        <SuggestionStrip changeFirst={changeFirst} forSeat={forSeat} confirmShow={confirmShow}
          api={api}
          sessionId={session.id}
          suggestions={view.suggestions.filter((card) => card.kind !== "character").reverse()}
          onChanged={onChanged}
        />
        <ShelfStrip onPictures={setPictures} api={api} campaignId={campaign.id} sessionId={session.id} sceneTitle={state.scene.title} version={state.version} onChanged={onChanged} />
        <PregenerateBox api={api} campaignId={campaign.id} sessionId={session.id} pending={state.pending_images} onChanged={onChanged} />
        <PendingPictures
          api={api}
          campaignId={campaign.id}
          sessionId={session.id}
          pending={state.pending_images.filter((image) => image.purpose !== "shelf")}
          jobs={state.jobs ?? []}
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
      </WaitingTray>
    </section>
  );
}
