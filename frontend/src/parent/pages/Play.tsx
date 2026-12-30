// Play page: run the session by hand. The state panel (with the adventure seed) sets the scene,
// the activity and the cast; the action set editor shows buttons to everyone or to one seat; the
// picks panel shows each seat's pick and resolves the action. The pictures panel asks for a
// picture ("Picture now") and approves or rejects the pictures that arrive. Every change re-reads
// the parent view (onChanged); the session.state signal does the same for changes made elsewhere,
// such as a child's pick or a finished picture.

import { PregenerateBox } from "../components/PregenerateBox";
import { ShelfStrip } from "../components/ShelfStrip";
import type { JSX } from "react";

import type { ApiClient } from "../../shared/api";
import type { ParentView } from "../../shared/types";
import { ActionSetEditor, seatName } from "../components/ActionSetEditor";
import { EncounterPanel } from "../components/EncounterPanel";
import { PendingPictures } from "../components/PendingPictures";
import { PicksPanel } from "../components/PicksPanel";
import { StatePanel } from "../components/StatePanel";
import { SteerBox } from "../components/SteerBox";
import { SuggestionStrip } from "../components/SuggestionStrip";

export interface PlayProps {
  api: ApiClient;
  view: ParentView;
  onChanged: () => void;
}

export function Play(props: PlayProps): JSX.Element {
  const { api, view, onChanged } = props;
  const { campaign, session, state } = view;
  const current = state.encounter?.order[state.encounter.index];
  return (
    <section data-testid="play-page" style={{ maxWidth: 1100, margin: "16px auto", padding: 16 }}>
      <h1 style={{ fontSize: 24 }}>
        Playing: {campaign.name}, {session.name}
      </h1>
      <section aria-label="Suggestions">
        <h2>Suggestions</h2>
        <SuggestionStrip
          api={api}
          sessionId={session.id}
          suggestions={view.suggestions.filter((card) => card.kind !== "character")}
          onChanged={onChanged}
        />
        <SteerBox api={api} sessionId={session.id} />
      </section>
      <ul
        data-testid="play-players"
        style={{ display: "flex", gap: 16, listStyle: "none", padding: 0 }}
      >
        {state.players.map((p) => (
          <li key={p.seat}>{seatName(p)}</li>
        ))}
      </ul>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(420px, 1fr))",
          gap: 16,
          alignItems: "start",
        }}
      >
        <StatePanel
          api={api}
          sessionId={session.id}
          state={state}
          seed={session.options.seed}
          onChanged={onChanged}
        />
        <div>
          <ShelfStrip api={api} campaignId={campaign.id} sessionId={session.id} sceneTitle={state.scene.title} version={state.version} onChanged={onChanged} />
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
          <EncounterPanel api={api} sessionId={session.id} state={state} onChanged={onChanged} />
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
        </div>
      </div>
    </section>
  );
}
