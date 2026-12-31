# Parent interface redesign and usability fixes (Phase 2)

Feature plan for `dollhouses-and-dragons`. Parent plan: `plan.md` (v0, Steps 1 to 14 done, M1
approved, M2 not yet run). This plan continues the step numbering at 15 and adds manual step M3.
State: REVIEWED 2026-12-30 (`docs/plan-review/parent-redesign-plan-review.html`); decisions RV1 to
RV6 and the review's fixes are folded in. Steps were renumbered then: old 20 is now 20 and 21, old
26 is now 27 and 28, so this plan runs from Step 15 to Step 42.

## 1. What This Feature Does

It rebuilds the parent control page as four screens (Home, Get ready, Play, Wrap up) so that one
parent, who is talking and watching two children, can run a session from one window that does not
move, with one-press paths for the things done most. It also fixes the defects found while walking
28 sample workflows on the real pages, including child tablets that keep old action buttons after a
session ends.

Beneficiary: the operator (the parent). Reason, in his words: the pieces work and he likes the
tools, but they are hard to use and the page is hard to navigate; the child screen was good apart
from action options lingering between sessions.

## 2. Existing Context

- Approved design: `docs/parent-redesign/parent-redesign.html` (clickable mock-up, before and after,
  fix list F1 to F25, the server changes table, decisions PR1 to PR8). Evidence:
  `docs/parent-redesign/findings/` (five walk reports, a mock-up review, a fact check) and
  `docs/parent-redesign/workflows.md` (the 28 workflows).
- Demo server for walk-throughs without subscription calls:
  `docs/parent-redesign/harness/serve_demo.py` (real app, canned text replies, fake pictures,
  scratch data folder).
- Parent page today: `frontend/src/parent/App.tsx` picks Setup, Lobby, Play or Ended from
  `GET /api/sessions/current`; `frontend/src/parent/pages/Play.tsx` stacks about ten always-open
  panels from `frontend/src/parent/components/`. No stylesheet and no UI library.
- Parent view: `build_parent_view` in `src/dnd/game/views.py` returns `campaign`, `session`,
  `state` (`GameState.to_dict`, `src/dnd/game/state.py`), `suggestions`, `story_so_far`,
  `saved_characters`, `paired_seats`, `open_avatar_seats`.
- Child view: `build_child_view` in the same file; keys in `CHILD_VIEW_KEYS` (`status`, `version`,
  `view_mode`, `me`, `party`, `scene_title`, `main_image_url`, `action_set`, `turn`). It is built
  only from approval events.
- Action sets: one slot (`state.action_set`); `decide_show`, `decide_pick`, `decide_resolve` in
  `src/dnd/api/play.py`. Resolve requires outcome text (`clean_text(body.outcome, "outcome")`,
  `play.py` `post_resolve`) and advances the turn when the set was aimed at the current actor.
- Suggestions: `src/dnd/ai/suggester.py` asks for mixed kinds, releases one card per
  `drip_interval_s`, each card lives `SUGGESTION_TTL_S`; routes are `steer`, `suggest-now` and
  `suggestions/{id}/approve` only.
- Pictures: `src/dnd/ai/image_jobs.py` (`tick` is the timer; `pictures_paused` and
  `picture_interval_s` from `src/dnd/settings.py`). `pending_images` entries carry `image_id`,
  `purpose`, `seat`, and `title` for shelf pictures only (`state.py`).
- Devices: `post_pair` in `src/dnd/api/auth.py` issues a seat-bound child token and publishes
  nothing; `paired_seats` means "holds a live token". Child tokens end with the session
  (`src/dnd/game/engine.py` revokes them before `session_ended` is appended). The summary is
  written before `session_ended` (`prepare_end`, `src/dnd/api/sessions.py`,
  `src/dnd/ai/summarizer.py`).
- Realtime: `frontend/src/shared/wsClient.ts` is shared by `ParentWsClient` and `ChildWsClient`.
- Rules that must survive (from `plan.md` and `AGENTS.md`): the approval gate; PIN, tokens in the
  `X-Dnd-Token` header, Host allow-list, bind guard, pairing codes, gated `/files`; privacy
  ("Child A", "Child B", nothing under `data/`); large read-aloud child buttons; no provider web
  APIs; `events.jsonl` append-only as the source of truth.

## 3. Scope

In scope:

- The Play screen and its server support, and fixes F1 to F13, before the play test (M2).
- Home, Get ready and Wrap up screens and the remaining fixes, after M2.
- Small child-screen changes PR6 a and c (scene title with the picture; a coloured, read-aloud
  "your turn" with the avatar) and the lingering-buttons fix.
- A suggested set of choices always ready in "Ask the children" (PR8).

Out of scope:

- Two action sets at once (one per child); a "Luna is choosing" line on the other child's screen
  (PR6 b, deferred).
- Keeping tablets paired across sessions (PR3 b). Tablets pair again each session.
- A phone layout for the parent page. A tablet gets the one-column fold only (PR2 a).
- Known items that need the real tools and have their own tracking: the launcher's first run,
  first-idea latency, characters drawn differently per picture.
- Any change to the security model, storage layout or provider adapters.

## 4. Impact Analysis

Search root for consumers: `src`, `frontend/src`, `tests`, `scripts` (Python and TypeScript files;
`frontend/dist`, `node_modules`, `data` excluded).

| File or interface | Change | Reason | Verified evidence |
|---|---|---|---|
| Parent view (`build_parent_view`) | New fields: `child_views`, `devices`, `rounds`, `suggested_set`, `child_url`; `pending_images` entries gain `title`, `requested_at`, `origin` | The top bar, tray and Get ready screen need them | Field list read in `src/dnd/game/views.py`; consumers of `paired_seats`: `src/dnd/api/sessions.py`, `src/dnd/game/views.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/pages/Lobby.tsx`, `frontend/src/parent/pages/pages.test.tsx`, `frontend/src/parent/components/pictures.test.tsx`, `tests/test_api_campaigns.py`, `tests/test_lobby.py` |
| Resolve (`post_resolve`, `decide_resolve`, `action_resolved`) | Outcome text optional; optional `choice_index`; new `action_reopened` event | "This happens", take down, Undo | Consumers of `action_resolved` and outcome: `src/dnd/api/play.py`, `src/dnd/game/events.py`, `src/dnd/game/state.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/pages/pages.test.tsx`, `tests/test_play.py`, `tests/test_state.py`, `tests/test_child_view.py`, `tests/test_encounter.py`, `scripts/smoke_real.py` |
| Event type list (`src/dnd/game/events.py`, mirrored in `frontend/src/shared/types.ts` `EVENT_TYPES`) | New types `action_reopened`, `suggestion_dismissed` | Undo, throw away | Both lists read; the TS list is a mirror and must change in the same step |
| Session end (`sessions.py` end route, `engine.py`, `summarizer.py`, `state.py` `_session_ended`) | Clear screens and end before the summary; fold clears `action_set` | F2, F1 | `session_ended` consumers: 22 files listed by the search, chiefly `tests/test_end_session.py`, `tests/test_child_view.py`, `tests/test_ws.py` |
| `frontend/src/shared/wsClient.ts` | Opt-in silence watchdog | F1 | Shared by `frontend/src/parent/ws.ts` and `frontend/src/child/ws.ts` |
| Pairing (`post_pair`, pairing codes route) | Publish to the parent on pair; a new code for a seat revokes that seat's earlier tokens | F3, F16 | `src/dnd/api/auth.py`, `src/dnd/core/auth.py`, `src/dnd/core/pairing.py` |
| Picture timer (`image_jobs.py` `tick`, `settings.py`) | Timer off by default; never during turns; never before a scene exists | PR5 b, issue #17 | `pictures_paused` consumers: `src/dnd/ai/image_jobs.py`, `src/dnd/api/settings.py`, `src/dnd/settings.py`, `frontend/src/parent/components/SettingsPanel.tsx`, `frontend/src/parent/components/suggestions.test.tsx`, `tests/test_avatars.py`, `tests/test_picture_timer.py`, `tests/test_settings.py`, `scripts/smoke_real.py` |
| Picture approval (`src/dnd/api/images.py`, `state.py`) | Approve a scene picture onto the shelf without showing it | "Keep for later" | Approving a scene picture always sets `main_image_id` today (`state.py`) |
| Suggester (`suggester.py`, `prompts.py`) | Dismiss a card; a standing action set; partial batches no longer warn; name ideas only for unnamed seats | Tray, PR8, F9, F17 | Routes read in `src/dnd/api/play.py`; `suggestions_paused` consumers: `suggester.py`, `api/settings.py`, `settings.py`, `SettingsPanel.tsx`, `suggestions.test.tsx`, `tests/test_settings.py`, `tests/test_suggester.py`, `scripts/smoke_real.py` |
| Character rename (`src/dnd/api/players.py`, `state.py` `_character_set`) | A rename keeps the character id and avatar | F15 | `resolve_character` derives the id from the name |
| Child page (`frontend/src/child/App.tsx`, `TurnBanner.tsx`, `ActionButtons.tsx`) | Title with picture, turn banner, re-read on wake, host-unreachable state | PR6, F1, F10, F23 | Read; the child view already carries `scene_title` and `turn` |
| Parent pages and components (`frontend/src/parent/**`) | Replaced screen by screen; old panels deleted in the step that replaces them | Redesign | `frontend/src/parent/pages/pages.test.tsx` (949 lines) asserts today's layout and will be rewritten with each screen |

## 5. New Components

- `frontend/src/parent/parent.css`: one stylesheet with CSS variables. No UI library.
- `frontend/src/parent/play/`: `NowBar.tsx`, `ChildMirror.tsx`, `AskBox.tsx`, `ButtonsUp.tsx`,
  `WaitingTray.tsx`, `StoryTab.tsx`, `TurnOrderTab.tsx`, `HeardTab.tsx`, `DevicePopover.tsx`.
- `frontend/src/parent/shell/TopBar.tsx` (steps line, microphone pill, device chips, waiting count,
  Settings, End).
- `frontend/src/parent/pages/Home.tsx`, `GetReady.tsx`, `WrapUp.tsx` (replace Setup, Lobby, Ended).
- `docs/parent-redesign/harness/check_layout.py`: the browser layout check (Step 20).
- Server: no new modules. New fields: `jobs` in the state's client shape (Step 27),
  `summary_pending` in the campaign read (Step 16). New routes: dismiss a suggestion, reopen the last round, another suggested
  set. New events: `action_reopened`, `suggestion_dismissed`.

## 6. Design Decisions

| Choice | Decision | Provenance | Rationale | Alternatives or unresolved state |
|---|---|---|---|---|
| PR1 Screen system | Four screens; Play is a fixed top bar, "Ask the children" left, "Waiting for you" right | operator, 2026-12-30 | Answers hard to use and hard to navigate | none open |
| PR2 Parent device | Host computer first; a tablet gets a one-column fold with the tray under the top bar | operator | He runs play from the host | phone layout out of scope |
| PR3 Tablets after a session | Pair again each session; codes shown without a click | operator | Keeps today's security rules | stay paired per campaign: rejected for now |
| PR4 Finishing a round | "This happens" on a choice, with Undo; typed outcome optional | operator | Matches what walkers did through "Use as outcome" | typed outcome as the norm: rejected |
| PR5 Timer pictures | Off by default; a "make a picture of this" offer on a new scene; never during turns | operator | Timer pictures interrupted play | timer on by default: rejected |
| PR6 Child screen | a: scene title with the picture; c: coloured, read-aloud "your turn" with avatar | operator | Helps the pre-reader; fixes F10 | b ("is choosing" line): deferred |
| PR7 Order | "Before" fixes and Play first, then the play test, then the other screens | operator | Play is where attention goes | none open |
| PR8 Suggested set | One suggested set always ready at the top of "Ask the children" | operator | Asking is the moment with least attention to spare | on-demand button with a wait: rejected |
| Child mirrors | The server builds each seat's child view with `build_child_view` and sends it in the parent view | agent default | One source of truth: the mirror cannot drift from what children see | recompute in the page: rejected (duplicate logic) |
| Undo | A new `action_reopened` event restores the last resolved set with its picks and the turn index; allowed only while no newer set or manual turn change exists | agent default | The event log stays append-only and tells the true story | re-send a fresh set (loses picks): rejected |
| Presence | Per-seat connected and last-seen come from live WebSocket subscriptions; not stored | agent default | Presence is not game history | storing it as events: rejected |
| Suggested set pacing (RV3) | A standing slot outside the drip queue; refreshed on a new scene, a new turn and a finished round, and on new talk only when the set is older than 60 s; at most one text call per 20 s; never swapped while the parent points at it or edits it; follows `suggestions_paused` | operator, 2026-12-30 (review) | Ready without a wait, bounded cost, no surprise under the finger | refresh on every transcript change: rejected (about three calls a minute) |
| "Offer a picture on a new scene" | A button in the top bar, not an automatic call | agent default | No subscription call without a press | automatic call on scene change: rejected (cost, surprise) |
| Timer default (RV2) | Keep the `pictures_paused` name on the wire; store it per session, and a new session starts with it true | operator, 2026-12-30 (review) | Every session starts quiet, whatever the last one did | one switch for all sessions: rejected |
| End of session (RV1) | Characters and picture clean-up stay before the end, under the lock; only the story moves after it; an owed story is finished at start-up or on a repeat End | operator, 2026-12-30 (review) | A stop at any point loses nothing | everything after the end: rejected (a stop loses characters and story) |
| Take down (RV4) | "Take the buttons down" never moves the turn; "This happens" or a typed outcome does | operator, 2026-12-30 (review) | Buttons are taken down to ask again | take-down advances the turn: rejected |
| Review depth (RV5) | Steps 24 (Undo), 27 (picture details and keep for later) and 36 (rename) use the deep review | operator, 2026-12-30 (review) | They change the event fold, the picture gate and saved characters | normal review: rejected |
| Step size (RV6) | The Play frame and the tray pictures are two steps each (20 and 21, 27 and 28) | operator, 2026-12-30 (review) | A failed review holds up less | one step each: rejected |
| Styling | Plain CSS file with variables | agent default | The frontend has no UI library and no linter; keep it that way | adding a component library: rejected |
| Step numbering | Continue at 15 in `plan.md`'s sequence; this file holds the steps, `plan.md` points here | agent default | One canonical plan stays the entry; the detail does not double its size | inline in `plan.md`: larger file |
| Picture rules | Three parent switches, on by default | operator, 2026-12-31 | Changes the earlier fixed nothing-scary rule for pictures only | Parent approval still applies to every picture |

No consequential choice is unresolved.

## 7. Build Steps

Conventions (from `plan.md` section 11): each step runs through `/build-step` in a worktree; steps
that touch tokens, pairing or the end-of-session path use `--reviewers deep`, the rest
`--reviewers code`. Browser-based reviewers are not used (the parent page sits behind a PIN). Every
step that adds a component includes a test that reaches it through the production entry point (the
FastAPI app, or the rendered parent or child app in vitest). Steps that change a shared field list
its consumers by search before landing and attach the result.

Steps 20 to 31 all edit the Play page: they run one after another, not in parallel.

Old panels: a step that replaces an old component deletes that component's file and moves or
removes its tests in the same step, and names the deleted file in its commit message.

Layout checks: vitest (jsdom) has no page layout, so every "does not move" or "same height" check
runs in a real browser through `docs/parent-redesign/harness/check_layout.py` (added in Step 20).
It needs `npm install` and `npm run build` in `frontend/` first (the demo server serves
`frontend/dist`), then
`uv run python docs/parent-redesign/harness/serve_demo.py --port 8471 --data <a new empty folder>`
and `uv run --with playwright python docs/parent-redesign/harness/check_layout.py --port 8471 --out docs/parent-redesign/evidence/step-<N>/`
(installed Chrome, as in the harness README). It writes the measured positions as JSON and exits
non-zero when a watched element moved.

### Phase 2a: before the play test

### Step 15: Child tablets leave an ended session
- **Problem:** A child tablet whose connection died silently keeps showing the last action buttons after the session ends (F1).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/shared/wsClient.ts`, `frontend/src/shared/wsClient.test.ts`, `frontend/src/child/ws.ts`, `frontend/src/child/App.tsx`, `frontend/src/child/App.test.tsx`, `src/dnd/game/state.py`, `tests/test_state.py`, `tests/test_frontend_types.py`
- **Produces:** an opt-in silence watchdog in the shared socket client, switched on by `ChildWsClient`, whose silence window is at least twice the server's ping interval (`WS_PING_INTERVAL_DEFAULT_S` in `src/dnd/config.py`; the server sends a JSON `ping` message each interval, which counts as a sign of life); the child screen re-reads its view on `visibilitychange` (visible), `online` and `pageshow`; `_session_ended` clears `action_set`.
- **Done when:** vitest: with fake timers, a child socket that receives nothing for the silence window is dropped and a second socket is opened, and a 1008 close on it calls `clearToken` and `onAuthRefused` once each; the parent client is unchanged (no watchdog unless the option is set); a socket that receives only `ping` messages inside the window is kept; `tests/test_frontend_types.py` checks the window constant is at least twice the server's ping interval. vitest: a child screen showing action buttons, whose next view read returns 401, shows the pair screen after a `visibilitychange` to visible. pytest: folding `player_added`, `session_started`, `action_set_shown`, `session_ended` gives `action_set is None`.
- **Depends on:** none

### Step 16: Ending clears the children's screens first
- **Problem:** Ending a session writes the story summary before the session is marked ended, so buttons stay live for the whole summary wait (F2).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers deep --isolation worktree
- **Files:** `src/dnd/api/sessions.py`, `src/dnd/api/campaigns.py`, `src/dnd/game/engine.py`, `src/dnd/ai/summarizer.py`, `src/dnd/storage/campaigns.py`, `src/dnd/main.py`, `frontend/src/shared/types.ts`, `tests/test_end_session.py`, `tests/test_ws.py`, `tests/test_api_campaigns.py`
- **Produces:** the order of End becomes: (1) under the session lock, as today, save the characters and remove unapproved pictures (both fast, no provider call); (2) revoke child tokens and append `session_ended`; (3) release the lock; (4) write the story summary in the background and save it to the campaign. Only the provider call moves (RV1). The summary is restartable: an ended session whose summary checkpoint (`summary.checkpoint.json`, already written by `session_summary`) does not match its last event has a summary owed; the server finishes owed summaries at start-up and on a repeat `POST /api/sessions/{sid}/end`. A late summary never overwrites a newer one: the story is saved only when no later session of that campaign has already saved its own, and creating a new session in a campaign waits for (or first finishes) that campaign's owed summary. `GET /api/campaigns/{cid}` gains `summary_pending` (the id of the session whose story is still being written, or null). A provider failure keeps today's fallback (the event digest) and publishes one `notices` message to the parent.
- **Done when:** pytest through the app with a text provider that blocks: after `POST /api/sessions/{sid}/end` is called, a child `GET /api/child/view` is refused and the child socket is closed with 1008 while the provider is still blocked; a child pick sent in that window is refused at once (it does not wait on the lock); the saved characters and approved pictures are already on disk while the provider is still blocked; the campaign read shows `summary_pending` equal to that session id, and null after the provider is released, when `story_so_far` holds the summary. Stop test: with the provider blocked after `session_ended` is written, build a new app on the same data folder (a restart); the owed summary is written at start-up and the characters are present. Repeat End on that session also finishes an owed summary. Order test: session 1's summary is blocked, session 2 of the same campaign cannot be created until it lands (or the create finishes it first), so `story_so_far` after both ends is session 2's. When the provider fails the session is still ended, the digest is saved as the story and one notice is published.
- **Depends on:** 15

### Step 17: A new session takes the next name
- **Problem:** Every new session is offered the name "Session 1" (F11).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/pages/Setup.tsx`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** the session name defaults to "Session N+1" from the selected campaign's session count.
- **Done when:** vitest renders the setup page with a campaign that has two sessions and the name field holds "Session 3"; selecting a campaign with none gives "Session 1"; a name the parent typed is not overwritten when the campaign selection changes.
- **Depends on:** none

### Step 18: The parent view carries each seat's child view
- **Problem:** The parent page cannot show what each child sees without re-deriving it.
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `src/dnd/game/views.py`, `src/dnd/api/sessions.py`, `frontend/src/shared/types.ts`, `tests/test_child_view.py`, `tests/test_api_campaigns.py`
- **Produces:** `child_views` in the parent view: one entry per seat (or one `party` entry), each the exact result of `build_child_view` for that seat.
- **Done when:** pytest through `GET /api/sessions/current`: for a per-child session with two players, `child_views` has both seats and each equals what `GET /api/child/view` returns for a token bound to that seat, after a scene, an approved picture, an action set aimed at one seat, a pick and an encounter turn; for a party session there is one `party` entry; an unapproved suggestion and a pending picture appear in no `child_views` entry.
- **Depends on:** none

### Step 19: The parent sees which tablets are connected
- **Problem:** The parent page is not told when a tablet pairs, and "paired" does not mean connected (F3).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers deep --isolation worktree
- **Files:** `src/dnd/api/auth.py`, `src/dnd/core/pubsub.py`, `src/dnd/ws/server.py`, `src/dnd/game/views.py`, `src/dnd/api/sessions.py`, `frontend/src/shared/types.ts`, `tests/test_pairing.py`, `tests/test_ws.py`, `tests/test_lobby.py`
- **Produces:** a `session.state` signal to the parent on a successful pair and when a child socket connects or drops; `devices` in the parent view: per seat `paired`, `connected`, `last_seen`. `paired_seats` stays for existing consumers.
- **Done when:** pytest through the app: a parent socket receives a signal within the test's wait after `POST /api/auth/pair`, and the next parent view shows that seat `paired` and not `connected`; after the child opens its socket the seat is `connected`; after the child socket closes the parent is signalled and the seat is not `connected`; a child token learns nothing about other seats' devices. The consumer search for `paired_seats` is attached with one row per call site.
- **Depends on:** none

### Step 20: Play page frame and top bar
- **Problem:** The Play page is four windows tall and moves by itself, so nothing can be read at a glance (P15, F7, F8, F13).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/parent.css`, `frontend/src/parent/App.tsx`, `frontend/src/parent/shell/TopBar.tsx`, `frontend/src/parent/pages/Play.tsx`, `frontend/src/parent/components/ParentControls.tsx`, `frontend/src/parent/components/MicPause.tsx`, `frontend/src/parent/components/Notices.tsx`, `frontend/src/parent/components/SettingsPanel.tsx`, `frontend/src/parent/pages/pages.test.tsx`, `docs/parent-redesign/harness/check_layout.py`, `docs/parent-redesign/harness/README.md`
- **Produces:** the stylesheet and the Play frame of the mock-up: a top bar (steps line, one microphone pill whose label comes from the server status, device chips from `devices`, waiting count, Settings as an overlay, End session with a confirmation whose main button keeps playing); below it two columns: today's composer and picks on the left, today's suggestions and pending pictures on the right. `ParentControls.tsx` (today's holder of Settings, the microphone switches and the transcript) is taken apart into the top bar and the overlay. The existing panels keep their behaviour in this step; later steps replace them. Play opens scrolled to the top. Under 1000 px wide it folds to one column with the right-hand column first. Also the layout script `check_layout.py` (see Conventions): it signs in on the demo server, starts a session with two players, brings up a busy Play page and records the position and size of the elements named on its command line across a list of events.
- **Done when:** vitest renders Play from a busy parent view (buttons up with one pick, an encounter, two suggestions, a pending picture, a job running) and finds in the top bar the waiting count and a microphone label that matches the server status for listening, paused and not working; End session needs a second press, and the confirmation's main button keeps playing. Layout script, saved under `docs/parent-redesign/evidence/step-20/`: the composer's send button keeps its position while a suggestion arrives, a pending picture arrives, a notice arrives, Settings opens and the End confirmation opens. `npm run typecheck` and `npm run build` pass.
- **Depends on:** 19

### Step 21: The Now bar and the tabs
- **Problem:** The scene, the picture, the buttons, the picks and whose turn it is are spread over four windows, and the parent cannot see what each child sees (P15).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/parent.css`, `frontend/src/parent/pages/Play.tsx`, `frontend/src/parent/play/NowBar.tsx`, `frontend/src/parent/play/ChildMirror.tsx`, `frontend/src/parent/play/StoryTab.tsx`, `frontend/src/parent/play/TurnOrderTab.tsx`, `frontend/src/parent/play/HeardTab.tsx`, `frontend/src/parent/components/StatePanel.tsx`, `frontend/src/parent/components/EncounterPanel.tsx`, `frontend/src/parent/components/TranscriptPane.tsx`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** a fixed-height Now bar under the top bar (one mirror per `child_views` entry, scene and activity, the picture showing with its title, a warning when the picture is not of the current scene, buttons up, turn); Story (today's `StatePanel`), Turn order (today's `EncounterPanel`) and "What I heard" (today's `TranscriptPane`) as tabs. Under 1000 px the right-hand tray sits directly under the Now bar.
- **Done when:** vitest renders Play from the same busy parent view and finds in the Now bar: the scene title, the shown picture's title, the question with the picking child marked, the current actor, and one mirror per `child_views` entry showing that entry's buttons; switching tabs keeps text typed in the Story tab. Layout script, saved under `docs/parent-redesign/evidence/step-21/`: the Now bar's height and the send button's position do not change while a suggestion, a pending picture and a notice arrive, a tab is switched and the End confirmation opens, at 1366 by 800. `npm run typecheck` and `npm run build` pass.
- **Depends on:** 18, 20

### Step 22: Ask the children
- **Problem:** Putting buttons up takes a scroll and four typed fields, replacing drops picks silently, and an empty question goes out (F6, F12, F19).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `src/dnd/api/play.py`, `src/dnd/ai/suggester.py`, `tests/test_suggester.py`, `frontend/src/parent/play/AskBox.tsx`, `frontend/src/parent/components/ActionSetEditor.tsx`, `frontend/src/parent/components/SuggestionStrip.tsx`, `frontend/src/parent/components/ApprovalCard.tsx`, `frontend/src/parent/pages/Play.tsx`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** "Ask the children": a question that defaults to the real text "What do you do?", two to four choices, "For" (Everyone or one child) that follows the current turn and says so, one-press "Yes / No" and "Again" for the last two questions asked in this session (kept in the page in this step, so a reload forgets them; Step 23 switches the source to `rounds`), and one rule for every way of putting buttons up (typed, preset, an idea's "Show buttons"): when any pick is in, ask "Replace anyway / Keep the current buttons" naming who picked. The "Quick action" tick box appears only during turns, labelled "Does not use the turn". Main amended this step on 2026-12-30. An action idea approval takes optional `for_seat`. Both parent writes accept `seen_action_set_id` and `seen_picks` together. Under the transaction lock a different set or more picks returns `409 picks_changed`. Omitting both preserves the existing behavior.
- **Done when:** vitest: sending with the untouched default posts the prompt "What do you do?"; an emptied question is refused with a message; "Yes / No" posts choices Yes and No to the seat chosen in "For"; during an encounter on a child's turn "For" preselects that child, and "Everyone" can still be chosen; with a pick in, the typed path, "Yes / No", "Again" and approving an action-set suggestion each show the question first and post nothing until "Replace anyway"; "Keep the current buttons" leaves the typed text in place. All four paths send the observed set and pick count. A stale write refreshes the view and asks again. App tests verify targeting, unknown-seat refusal, unchanged picks and offers after stale writes, successful retries, and child isolation before approval.
- **Depends on:** 21

### Step 23: Say what happens in one press
- **Problem:** Finishing a round needs outcome text, the picks are far from the choices, the outcome vanishes, and the turn moves without a word (PR4, F5).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `src/dnd/api/play.py`, `src/dnd/game/state.py`, `src/dnd/game/views.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/play/ButtonsUp.tsx`, `frontend/src/parent/play/NowBar.tsx`, `frontend/src/parent/play/AskBox.tsx`, `frontend/src/parent/components/PicksPanel.tsx`, `frontend/src/parent/components/EncounterPanel.tsx`, `tests/test_play.py`, `tests/test_encounter.py`, `tests/test_state.py`, `frontend/src/parent/pages/pages.test.tsx`, `scripts/smoke_real.py`
- **Produces:** resolve accepts an empty outcome and an optional `choice_index`; a resolve with neither a `choice_index` nor outcome text is a take-down: it clears the buttons and never moves the turn (RV4), so only "This happens" or a typed outcome advances an encounter turn; `rounds` in the parent view (the last ten finished or replaced sets: prompt, choices, picks by seat, what happened); in the Now bar each choice shows who picked it and a "This happens" button, plus "Take the buttons down"; a "Just now" line with the last round; when resolving moved the turn, a line says whose turn it is now, and the Next button is labelled with who follows.
- **Done when:** pytest through the app: resolve with `choice_index` and no outcome succeeds and the child views lose the buttons; resolve with neither succeeds (taken down), and during an encounter on the aimed child's turn it leaves the turn index unchanged and writes no `turn_advanced`, while a resolve with a `choice_index` on the same set-up advances it; a `choice_index` outside the choices is refused; `rounds` lists the round with picks and the chosen choice, and lists a replaced set as replaced with its picks; sessions recorded before this step still fold. vitest: pressing "This happens" on a choice posts that index; after a resolve that advanced the turn the page shows the new actor's name and "Next: <the one after>"; "Again" offers the last two prompts from `rounds` and still does after a reload. The consumer search for `action_resolved` and outcome is attached.
- **Depends on:** 22

### Step 24: Undo the last round
- **Problem:** One wrong press on "This happens" clears both tablets with no way back.
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers deep --isolation worktree
- **Files:** `src/dnd/game/events.py`, `src/dnd/game/state.py`, `src/dnd/api/play.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/play/ButtonsUp.tsx`, `tests/test_play.py`, `tests/test_state.py`, `tests/test_encounter.py`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** event `action_reopened` and a parent-only route that restores the last resolved set with its picks and the turn index it had; an Undo button on the "Just now" line while undo is allowed. The fold keeps one "can undo" record, written by `action_resolved` (the set, its picks, the turn index before it and the `next_turn_index` it wrote). The `turn_advanced` that resolve itself appends right after (same index as `next_turn_index`) leaves the record alone; every other event that changes buttons, turns or the cast clears it: `action_set_shown`, any other `turn_advanced`, `encounter_started`, `encounter_ended`, `player_added`, `enemy_added`, `enemy_removed`, `session_ended`, and `action_reopened` itself.
- **Done when:** pytest through the app: after resolve, reopen puts the same set id, choices and picks back in the parent view and the child views, and restores the encounter index; reopen is refused once a newer set has been shown, the turn was changed by hand (Next), the encounter was ended or a new one started, an enemy in the order was removed, or the session ended; it is still allowed right after a resolve that advanced the turn; the `rounds` entry is removed by the reopen. vitest: Undo is offered after a resolve and not after a new set is shown. The event list in `src/dnd/game/events.py` and its mirror in `frontend/src/shared/types.ts` both contain the new type (`tests/test_frontend_types.py` checks the two lists match).
- **Depends on:** 23

### Step 25: Ideas wait in a tray with three answers
- **Problem:** Idea cards arrive above the work area, push the page around, and can only be approved as written or left to expire (P7, C8).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `src/dnd/ai/suggester.py`, `src/dnd/api/play.py`, `src/dnd/game/events.py`, `src/dnd/game/state.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/play/WaitingTray.tsx`, `frontend/src/parent/play/StoryTab.tsx`, `frontend/src/parent/play/AskBox.tsx`, `frontend/src/parent/components/SteerBox.tsx`, `frontend/src/parent/components/SuggestionStrip.tsx`, `tests/test_suggester.py`, `tests/test_play.py`, `tests/test_state.py`, `frontend/src/parent/components/suggestions.test.tsx`
- **Produces:** a dismiss route and `suggestion_dismissed` event (with its fold handler in `state.py`: the module refuses to import unless every event type has one; it changes nothing but `version`, like `suggestion_offered`); the "Waiting for you" tray on the right, newest first, with a count that matches the top bar; each idea has "Use" (or "Show buttons"), "Change first" and "Throw away". "Change first" loads an action set into "Ask the children" and a scene or activity into the Story tab as a draft marked "not on the screens yet"; nothing changes for the children until the parent presses Show or Set. The steering note stays visible after it is sent; "Give me an idea" shows that it is working; an "Ideas: Off, Calm, Normal, Busy" switch writes the existing pacing settings at once.
- **Done when:** pytest through the app: dismissing a card removes it from the parent view, appends the event, and a later approve of that id is refused; no child view changes. vitest: "Change first" on a scene idea leaves the Now bar's scene and every `child_views` entry unchanged and posts nothing until Set; "Change first" on an action set fills the composer and posts nothing until Show; with something already typed in the composer it refuses to overwrite; each pace choice sends one settings request with the mapped `suggest_interval_s`, `drip_interval_s` and `suggestions_paused` values (the mapping table is in the component and asserted; every value lies inside `SETTING_LIMITS` in `src/dnd/config.py`: idea calls 30 to 600 s, drip 5 to 120 s; Normal is today's defaults). Layout script (`evidence/step-25/`): the send button does not move while three ideas arrive in the tray and one is thrown away.
- **Depends on:** 22

### Step 26: Idea problems are reported once and plainly
- **Problem:** "Could not use the text provider's suggestions" appears even when the other ideas in the batch were used, stacks, and outlives the session (F9).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `src/dnd/ai/suggester.py`, `frontend/src/parent/components/Notices.tsx`, `frontend/src/parent/App.tsx`, `tests/test_suggester.py`, `frontend/src/parent/App.test.tsx`
- **Produces:** a batch with at least one usable idea raises no warning; a wholly unusable batch or a failed call raises one notice in plain words; the page shows one line per distinct message with a count, inside the tray, and clears notices when the session changes.
- **Done when:** pytest: a reply with three valid cards and one invalid card publishes no notice and offers three cards; a reply with none valid, or a provider error, publishes one. vitest: two identical notices render as one line with "2"; notices from one session are gone after the view changes to another session or to no session.
- **Depends on:** 25

### Step 27: Pictures in the tray say what they are
- **Problem:** A waiting picture has no title, no age and no origin, a picture being made has no timer, and a new picture can only be shown at once or rejected (P8, C6).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers deep --isolation worktree
- **Files:** `src/dnd/game/state.py`, `src/dnd/ai/image_jobs.py`, `src/dnd/api/images.py`, `src/dnd/storage/shelf.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/play/WaitingTray.tsx`, `frontend/src/parent/components/PendingPictures.tsx`, `tests/test_image_jobs.py`, `tests/test_shelf.py`, `tests/test_files_gate.py`, `tests/test_state.py`, `frontend/src/parent/components/pictures.test.tsx`
- **Produces:** `image_requested` records `origin` (`parent` or `timer`; an old event without it folds as `parent`); every `pending_images` entry carries `title`, `requested_at` (the request event's time) and `origin`; the state's client shape gains `jobs`, a list of `{job_id, purpose, seat, title, requested_at, origin}` for pictures being made. `open_jobs` stays a list of ids, unchanged, for its existing consumers. Approving a scene picture takes an optional "keep for later" flag that puts it on the campaign shelf without changing the main picture. The tray shows a row per picture being made (title and a running time) and per waiting picture (thumbnail, title, "made by the timer" when so, "Show the children", "Keep for later", "Throw away"); avatars are labelled as avatars with their own buttons (F20).
- **Done when:** pytest through the app: a requested scene picture's `jobs` entry and pending entry carry the scene title, a request time and `parent`; a timer picture carries `timer`; `open_jobs` is still the list of job ids; a log recorded before this step folds with `origin` `parent`; approve with keep-for-later leaves `main_image_id` and every child view unchanged, lists the picture on the shelf, and a child token is refused that file until it is shown. vitest: the making row shows elapsed time from `requested_at`; an avatar pending picture has no "Show the children" button. Layout script (`evidence/step-27/`): the send button does not move while a picture is being made and when it arrives. The consumer searches for `pending_images` and `open_jobs` are attached with one row per call site.
- **Depends on:** 21

### Step 28: Approved pictures one press away
- **Problem:** Showing a picture the campaign already has means scrolling to the shelf, and asking for a new one is in another panel (P8).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/play/NowBar.tsx`, `frontend/src/parent/components/ShelfStrip.tsx`, `frontend/src/parent/components/PendingPictures.tsx`, `frontend/src/parent/parent.css`, `frontend/src/parent/components/pictures.test.tsx`
- **Produces:** the Now bar gets a strip of the campaign's approved pictures (including ones kept for later in Step 27): one press shows one to the children, a ring marks the one showing, and a "New picture" button asks for a picture of the current scene.
- **Done when:** vitest: pressing a strip picture posts the existing show-shelf-picture request for it and the ring moves to it once the view says it is the main picture; a picture kept for later appears in the strip; "New picture" posts the existing picture request once and is disabled while the request is in flight. Layout script (`evidence/step-28/`): the Now bar's height is the same with no approved pictures and with twelve.
- **Depends on:** 27

### Step 29: Pictures are made when asked
- **Problem:** The picture timer makes pictures nobody asked for, during turns and before any scene exists (PR5, issue #17).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `src/dnd/settings.py`, `src/dnd/ai/image_jobs.py`, `src/dnd/api/settings.py`, `frontend/src/parent/play/WaitingTray.tsx`, `frontend/src/parent/play/NowBar.tsx`, `frontend/src/parent/components/SettingsPanel.tsx`, `tests/test_picture_timer.py`, `tests/test_settings.py`, `scripts/smoke_real.py`
- **Produces:** the picture timer's on or off switch is kept per session, like `picture_interval_s` (the stored key carries the campaign and session id), and a new session starts with it off even when the last session had it on (RV2); when it is on, the timer skips while an encounter is running and while the scene title is empty; a "Pictures: When I ask, Every 5 min" switch in the tray (the minutes come from the session's `picture_interval_s`, default 5 minutes for a new session, inside the existing limits); when the picture showing is not of the current scene the Now bar offers "Show the matching picture" (a shelf picture with the scene's title) or "Make a picture of this".
- **Done when:** pytest with the timer clock: a fresh session requests no picture after the interval; a session whose timer was switched on is ended and the next session of the same campaign, on the same data folder, requests no picture after the interval; with the timer switched on, none is requested before a scene is set, none during an encounter, and one is requested after the interval once a scene exists and no encounter runs. vitest: after a scene change with no matching shelf picture the Now bar shows "Make a picture of this", and with one it shows "Show the matching picture". The consumer search for `pictures_paused` is attached; `scripts/smoke_real.py` still runs its picture check with the timer switched on explicitly.
- **Depends on:** 28

### Step 30: A suggested set is ready when asking
- **Amendment:** The smoke cycle measures one idea batch, one standing set, one picture and one summary. It checks the standing set reaches the child only after the parent shows it.
- **Problem:** When the parent goes to ask the children there is no suggested set of choices in that place (PR8).
- **Type:** code
- **Status:** DONE (2026-12-31)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `src/dnd/ai/suggester.py`, `src/dnd/ai/prompts.py`, `src/dnd/api/play.py`, `src/dnd/game/views.py`, `src/dnd/api/sessions.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/play/AskBox.tsx`, `tests/test_suggester.py`, `tests/test_play.py`, `frontend/src/parent/components/suggestions.test.tsx`, `docs/parent-redesign/harness/serve_demo.py`
- **Produces:** the suggester keeps one standing action set for the open session during play, outside the drip queue and without the two-minute expiry: it asks the text tool for exactly one action set (the prompt names the current scene, the current turn when there is one, and the recent transcript), and asks again when the scene changes, the current turn changes or a round is finished (RV3). New talk alone refreshes it only when the set on offer is older than 60 s. At most one call per 20 s, never while ideas are off. The standing set has its own call slot, so it does not wait behind an idea batch, and at most one standing-set call runs at a time. The page never swaps the set under the parent: while the pointer or keyboard focus is inside the suggested-set box, or the set has been loaded with "Change first", a newer set waits and a small "newer suggestion ready" mark is shown; it takes over when the pointer and focus leave. `suggested_set` in the parent view; a parent-only "another" route. At the top of "Ask the children": the suggested question and choices with "Show buttons", "Change first" and "Another".
- **Done when:** pytest with a fake provider and the timer clock: after play starts a `suggested_set` appears without `suggest-now`; changing the scene replaces it, as does a turn change and a finished round; new transcript lines alone cause no call while the set is younger than 60 s and one call once it is older; two changes inside 20 s cause one call; a standing-set call is started while an idea batch call is still running; with `suggestions_paused` no call is made and the field is empty; showing it goes through the same decision as any action set, so it is refused outside play and appears in child views only after the parent's request; it is absent from every child view before that. vitest: "Show buttons" posts the set to the seat chosen in "For" and obeys the replace question from Step 22; "Change first" fills the composer and posts nothing; "Another" calls the route and keeps the old set on screen until a new one arrives; a new `suggested_set` that arrives while focus is inside the box leaves the shown question and choices unchanged, shows the mark, and "Show buttons" posts the choices that are on screen.
- **Depends on:** 22, 25

### Step 31: Reconnect a tablet during play
- **Problem:** A child who closes the tab mid-play cannot rejoin, and two tablets can hold one seat (F4, F16).
- **Type:** code
- **Status:** DONE (2026-12-31)
- **Issue:** #
- **Flags:** --reviewers deep --isolation worktree
- **Files:** `src/dnd/api/auth.py`, `src/dnd/core/auth.py`, `src/dnd/core/pairing.py`, `frontend/src/parent/play/DevicePopover.tsx`, `frontend/src/parent/shell/TopBar.tsx`, `frontend/src/parent/play/ChildMirror.tsx`, `tests/test_pairing.py`, `tests/test_auth.py`, `tests/test_ws.py`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** issuing a new code for a seat revokes that seat's earlier child tokens and closes their sockets; a device chip per seat in the top bar opens an overlay with the seat's state and "New code"; the code is shown there with the time it has left until the seat connects (a code lives five minutes, `CODE_TTL` in `src/dnd/core/pairing.py`); an expired code is shown as expired with "New code", never as a live code; a seat that is not connected shows as "Not connected" in its mirror.
- **Done when:** pytest through the app during play: a new code for a seat makes the old token's next request fail and closes its socket with 1008; pairing with the new code yields a working token for the same seat and character; other seats' tokens are untouched; the rate limit on codes still holds. vitest: the mirror of a seat with `connected` false reads "Not connected"; with fake timers, a code past its `expires_at` is shown as expired. Layout script (`evidence/step-31/`): the send button and the Now bar do not move when the seat overlay opens and closes.
- **Depends on:** 19, 21

### Step 32: The child screen names the scene and the turn
- **Amendment:** Only a shared screen receives the acting player's seat identifier in its turn field, so it can select the correct approved avatar even when names coincide.
- **Problem:** After a new scene the children see the old picture and no title, and the turn banner is plain text a pre-reader cannot tell apart (PR6, F10).
- **Type:** code
- **Status:** DONE (2026-12-31)
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/child/App.tsx`, `frontend/src/child/components/MainPicture.tsx`, `frontend/src/child/components/TurnBanner.tsx`, `frontend/src/child/tts.ts`, `frontend/src/child/App.test.tsx`, `frontend/src/parent/play/ChildMirror.tsx`
- **Produces:** the scene title is shown with the picture as well as without one; "your turn" is a coloured banner with the child's avatar and is read aloud once when the turn becomes theirs; another player's turn shows the approved turn name and a generic seat icon on a single-seat device. A party device uses the avatar for the acting seat from its existing party view. The parent's mirrors match.
- **Done when:** vitest: a child view with a main picture and a scene title renders both; a view whose `turn` is the device's own seat renders the highlighted banner with the avatar and calls the read-aloud function once, and not again on a re-render with the same turn; another seat's turn renders the quiet banner with a generic icon on a single-seat device and the matching approved avatar on a shared device; nothing in the banner uses colours or words outside the existing friendly set (no red, no warning words).
- **Depends on:** 21

### Step 32a: Match the built Play screen to the approved mock-up
- **Problem:** Busy Play clipped picks and mirrors, used developer labels, and placed large picture and story editors outside the approved layout.
- **Type:** code
- **Status:** DONE (2026-12-31)
- **Produces:** The 318 px desktop Now bar, tablet mirrors and picture shelf, suggested-question strip, compact Story editor and scrollable review tray follow the approved interactive mock-up. Private notes, typed outcomes and shelf preparation remain available.
- **Done when:** The busy two-tablet demo passes the visible-copy, overflow and first-window checks at 1366 by 800. The Now bar and send button retain their geometry across events on desktop and at 820 by 1180. The builder compares the screenshots with the mock-up and runs the project gates.
- **Evidence:** `docs/parent-redesign/evidence/step-32a/`
- **Depends on:** 32

### Phase 2b: after the play test

### Step 32b: Give sign-in, setup and lobby the Play screen look

- **Type:** code
- **Status:** DONE (2026-12-31)
- **Produces:** Shared parent styling from PIN setup through session end, selectable campaign cards, a compact session form, player cards with avatar review and pairing codes, a fixed Start bar and a Settings overlay.
- **Evidence:** Run `check_setup_lobby.py` beside `check_layout.py`, each against a fresh demo server. The measurements and screenshot directory are under `docs/parent-redesign/evidence/step-32b/`.

### Step 32c: Edit the picture style in Settings

- **Type:** code
- **Status:** DONE (2026-12-31)
- **Produces:** A parent-only style shared by scene pictures, prepared pictures and avatars. Saving or restoring the built-in style takes effect on the next picture request. The safety and output rules stay fixed.
- **Evidence:** Run `check_setup_lobby.py --settings-only` against a fresh demo server. The Settings overlay measurements and local screenshots are under `docs/parent-redesign/evidence/step-32c/`.

### Step 32d: Make the three picture rules optional in Settings

- **Type:** code
- **Status:** DONE (2026-12-31)
- **Produces:** Three parent-only switches shared across sessions. Each switch applies immediately to new scene, timer, prepared and avatar picture requests. With all three enabled, prompts retain the original wording.
- **Evidence:** Run `check_setup_lobby.py --settings-only` against a fresh demo server with `--out docs/parent-redesign/evidence/step-32d`. The JSON records first-view visibility and the local screenshot is `settings-window.png`.

### Step 32e: Describe one new scene picture

- **Type:** code
- **Status:** DONE (2026-12-31)
- **Produces:** The parent can edit a scene description for one picture from either request button. The waiting tray shows that description while the job runs and while the picture awaits approval.
- **Request:** Both buttons open a box prefilled with the scene title and detail. Submitting the original text keeps the existing request. An edit supplies an optional description, limited to 400 characters after cleaning. The prompt puts it in the scene detail, omits the activity, and trims other data first. Disabling the kind-creatures rule changes the enemy list key to `foes`.
- **Approval:** The event, open job and pending picture retain the description. The description applies only to that job. The children see the resulting picture when the parent approves it for display.
- **Evidence:** Run the layout harness with the Now bar and send button watched, using `--events busy picture-box` and `--events suggestion making ready notice picture-box` against fresh demo servers. Desktop and tablet measurements are under `docs/parent-redesign/evidence/step-32e/`.

### Step 33: Home screen
- **Problem:** A returning parent cannot see what happened last time and must rebuild the session from an empty form (P2, P12).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/pages/Home.tsx`, `frontend/src/parent/pages/Setup.tsx`, `frontend/src/parent/App.tsx`, `frontend/src/parent/shell/TopBar.tsx`, `src/dnd/api/campaigns.py`, `src/dnd/storage/campaigns.py`, `tests/test_api_campaigns.py`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** Home replaces Setup: a card per campaign with the story so far, its sessions, the saved characters with their pictures, and one main button "Start Session N with the same players", which creates the next session with the last session's options and seed and seats the same children with the same characters; "Change options" unfolds screens, adventure, microphone and players; "New campaign" stays. `GET /api/campaigns/{cid}` also returns the last session's options and players.
- **Done when:** pytest through the app: the campaign response carries the last session's options, seed and players with their character ids. vitest: for a campaign with one ended session the main button creates a session named "Session 2" with the same options and posts both players with their saved characters, after which the page is on Get ready; a campaign with no session shows the short new-session form; the story so far is visible on Home.
- **Depends on:** 20

### Step 34: Get ready: players and their tablets
- **Problem:** The lobby hides saved characters, shows codes one at a time behind a button, and gives no address for the child page (P3, P14, C1, F14).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/pages/GetReady.tsx`, `frontend/src/parent/pages/Lobby.tsx`, `frontend/src/parent/components/PlayerCard.tsx`, `frontend/src/parent/components/PairingCodes.tsx`, `src/dnd/game/views.py`, `src/dnd/api/sessions.py`, `frontend/src/shared/types.ts`, `tests/test_lobby.py`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** Get ready replaces Lobby: one row per child (label, character with a picker that shows saved characters and their pictures for that row only, name ideas as chips only on rows without a character), and per seat the pairing code shown without a click and renewed by the page when it expires (five minutes) while the seat is still unpaired and Get ready is open; if the server reports that codes were cancelled after too many wrong tries, the row says so and offers "New code" instead of showing a dead code; the child page address (`child_url` in the parent view, from the configured home-network address, absent when none is set), and "Connected" from `devices`; one row for the shared tablet in party mode; a bottom bar with what is still missing and "Start playing".
- **Done when:** pytest: the parent view carries `child_url` when a home-network address is configured and omits it otherwise; no child route returns it. vitest: entering Get ready requests a code for each unpaired seat once and shows it; with fake timers, a code that reaches its `expires_at` is replaced by one new request for that seat only, and no request is made for a paired seat; a seat whose `devices` entry turns connected shows "Connected" and hides its code; choosing a saved character in Child B's row posts it for Child B's seat; party mode shows one tablet row.
- **Depends on:** 19, 33

### Step 35: Get ready: pictures for tonight and character pictures
- **Problem:** Prepared pictures and avatars arrive full size, push the page around, and show no "being made" or "approved" state (P4, P5).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/pages/GetReady.tsx`, `frontend/src/parent/components/PregenerateBox.tsx`, `frontend/src/parent/components/AvatarApproval.tsx`, `frontend/src/parent/components/ShelfStrip.tsx`, `frontend/src/parent/components/pictures.test.tsx`
- **Produces:** "Pictures for tonight": a fixed-size slot per picture with its title, a running time while it is made, "Looks good" and "Try again" when it arrives, and "Approved" afterwards; a character picture slot of fixed size in each child's row with the same states, keeping the current picture until the parent chooses.
- **Done when:** vitest: adding a title creates one slot showing elapsed time; when the pending shelf picture arrives the slot shows "Looks good" and "Try again" and the count of approved pictures does not change until "Looks good"; a new character picture leaves the row's height unchanged between making, review and approved (asserted on the rendered slot size class), and "Keep the old one" rejects the new picture.
- **Depends on:** 27, 34

### Step 36: A rename keeps the character
- **Problem:** Fixing a typo in a character's name makes a new character, drops the avatar and leaves the misspelt one saved (F15).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers deep --isolation worktree
- **Files:** `src/dnd/api/players.py`, `src/dnd/game/state.py`, `src/dnd/storage/campaigns.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/pages/GetReady.tsx`, `tests/test_lobby.py`, `tests/test_avatars.py`, `tests/test_end_session.py`
- **Produces:** a rename operation for a seat's current character that keeps `character_id` and the avatar and updates the saved character's name at session end. No new event type: the rename appends `character_set` with the same `character_id` and the new name (the fold already keeps the avatar when the id is unchanged). Name lookup after a rename: a typed name is matched against saved characters' current names first, so typing the new name finds the renamed character and the old spelling is free for a new character, which gets its own id; choosing a different character remains a separate action. In Get ready the name field starts filled and editing it is a rename.
- **Done when:** pytest through the app: renaming a seat's character with an approved avatar keeps the same `character_id` and `avatar_image_id`; after the session ends the campaign has one saved character under the new name with its picture, and none under the old name; the next session offers it with the picture attached; choosing another saved character still switches character and avatar; after renaming "Lnua" to "Luna", typing "Luna" for a seat in a later session picks the renamed character with its picture, and typing "Lnua" makes a new character without touching it. Sessions recorded before this step still fold.
- **Depends on:** 34

### Step 37: Rename or redraw a character during play
- **Problem:** A character cannot be renamed or given a new picture once play has started (C12).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/play/DevicePopover.tsx`, `frontend/src/parent/play/WaitingTray.tsx`, `src/dnd/api/players.py`, `tests/test_avatars.py`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** "Rename character" and "New character picture" in the seat overlay during play; the new picture waits in the tray labelled as that character's picture with "Looks good" and "Try again".
- **Done when:** pytest through the app during play: a rename and an approved new avatar both reach that seat's child view, and the avatar reaches it only after approval. vitest: the tray row for a pending avatar names the character and has no "Show the children" button.
- **Depends on:** 31, 36

### Step 38: Wrap up screen
- **Problem:** The end of a session shows the story once and then drops the parent into an empty setup form (P12).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/pages/WrapUp.tsx`, `frontend/src/parent/pages/Ended.tsx`, `frontend/src/parent/App.tsx`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** Wrap up replaces Ended: the story so far (shown as "being written" while the campaign read's `summary_pending` from Step 16 names this session), tonight's rounds, the pictures shown, and "Done", which goes to Home where the session now appears as last time.
- **Done when:** vitest: after End the page shows Wrap up with the rounds from the last parent view; while `summary_pending` names the ended session the page shows "being written" (even when an older story is present) and reads the campaign again; the story text appears once `summary_pending` is null; "Done" shows Home with the ended session listed.
- **Depends on:** 16, 23, 33

### Step 39: Name ideas only where they are needed
- **Problem:** Character name ideas go to children who already have a character, and ideas repeat things already used (F17, F18).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `src/dnd/ai/prompts.py`, `src/dnd/ai/suggester.py`, `tests/test_suggester.py`
- **Produces:** in the lobby the prompt lists only seats without a character and a card for a named seat is dropped; in play a card whose title equals the current scene, the current activity, a present character or enemy, or the prompt of the set on screen is dropped.
- **Done when:** pytest: a reply with name cards for a named and an unnamed seat offers only the unnamed seat's card; a play reply repeating the current scene title and an enemy already present offers neither; dropping such cards raises no notice.
- **Depends on:** 26

### Step 40: The child screen shows when the host is unreachable
- **Problem:** With the host computer stopped the child screen looks live, and a "retry?" mark outlives the outage (F23).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/child/App.tsx`, `frontend/src/child/components/ActionButtons.tsx`, `frontend/src/child/App.test.tsx`
- **Produces:** while the socket is not connected the buttons are dimmed with a friendly "waiting for the grown-up's computer" line; error marks clear when the view is re-read.
- **Done when:** vitest: a socket state other than ready dims the buttons and shows the line; a pick that failed shows its mark, and the mark is gone after the next successful view read.
- **Depends on:** 15

### Step 41: Typed text survives a reload
- **Problem:** A half-typed question or outcome is lost when the parent tab reloads (F24).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/play/AskBox.tsx`, `frontend/src/parent/play/StoryTab.tsx`, `frontend/src/parent/pages/pages.test.tsx`
- **Produces:** the composer and Story drafts are kept in `sessionStorage` per session id and restored after a reload; cleared when sent or when the session changes.
- **Done when:** vitest: text typed in the composer is present after the component is unmounted and mounted again for the same session, absent for another session, and absent after it was sent.
- **Depends on:** 25

### Step 42: The wrong-PIN message reads once
- **Problem:** The message reads "Wrong PIN (wrong PIN; 4 attempts remaining)" (F22).
- **Type:** code
- **Issue:** #
- **Flags:** --reviewers code --isolation worktree
- **Files:** `frontend/src/parent/components/pinForm.ts`, `frontend/src/parent/components/PinLogin.tsx`, `frontend/src/parent/App.test.tsx`
- **Produces:** one sentence: "Wrong PIN. 4 attempts left."
- **Done when:** vitest: a refused login with attempts remaining renders the single sentence with the count from the server, and the locked state still shows its countdown.
- **Depends on:** none

### Manual steps

### Step M3: Re-walk and observation run on the new Play screen
- **Problem:** The redesign's numbers are estimates until the same workflows are walked on the built pages, and the suggested set and the picture timer run in the background.
- **Type:** operator
- **Issue:** #
- **Source step:** Steps 15 to 32
- **Produces:** a run note with measured counts and any problems. No code.
- **Commands:**
  ```powershell
  cd 
  uv run python docs/parent-redesign/harness/serve_demo.py --port 8471 --data "$env:TEMP\dnd-m3-demo"
  ```
  ```powershell
  powershell -File scripts\launch.ps1
  ```
  ```powershell
  uv run python scripts/replay_transcript.py tests/fixtures/sample_session.txt --minutes 15
  ```
- **What to look for:**
  | Check | Expected outcome |
  |---|---|
  | Glance test | From one 1366 by 800 window of a busy Play page: scene, picture, buttons and who picked, whose turn, what is waiting and the microphone are all readable |
  | Stillness | The send button does not move while ideas and pictures arrive, a seat overlay opens and End is pressed |
  | Ten-minute session (C13) | Walked start to end with two child pages; clicks, typed fields, scrolls and eye jumps counted and set beside 34, 19, 10 and 21 |
  | Approval gate | Nothing reaches a child page without a parent press, checked in the child pages and `GET /api/child/view` |
  | Suggested set, real tool | With real providers and the replayed transcript for 15 minutes: the time from a scene change to a new set is measured and written down (the first M1 idea took 72 s, later ones about 16 s, so no target is fixed before this run), the set changes on a new turn and a finished round, it does not change while the pointer is on it, and the number of text calls is written down |
  | Pictures, real tool | No picture is made unasked; one asked for shows its running time and arrives with its title |
  | Session end | Buttons leave both child pages within 2 s of End, before the story is written; a child page whose network was cut during End reaches the code screen within a minute |
- **Done when:** the run note is saved under `docs/runs/` and problems that would spoil play are listed for fixing before M2.
- **Depends on:** 32

M3 can be run for the operator in a build window, as M1 was, except the judgement of the suggested
sets' quality. M2 (the play test with the children, `plan.md`, issue #14) follows M3. Phase 2b
starts after M2.

## 8. Risks and Open Questions

| Item | Consequence | Mitigation or owner | Blocking |
|---|---|---|---|
| Step 16 reorders the end of a session around token revocation and the summary | A mistake could leave a session half ended or lose the summary | Deep review; tests for a blocked and a failing provider; storage of characters and pictures asserted unchanged | no |
| Rewriting `pages.test.tsx` with each screen can hide a lost behaviour | A regression is approved inside a large test diff | Each step keeps the behaviours it does not replace asserted; reviewers treat removed assertions as suspect | no |
| The suggested set adds text calls | Subscription use rises | Calls only on a new scene, a new turn, a finished round, or talk after the set is 60 s old; at most one per 20 s; none while ideas are off; M3 writes down the count | no |
| The standing set could repeat the question just asked | It looks stale | The refresh triggers include a finished round; Step 39's repeat filter applies | no |
| Presence comes from sockets | A tablet on a dead link shows connected until the server's ping timeout | The top bar shows last seen; Step 15's watchdog shortens the child's side | no |
| `action_reopened` changes how old logs read | None for old sessions; new logs need the new fold | Fold tests include logs with and without the event | no |
| The fixed-height top bar wastes space when little is up | Less room for the composer on a short window | Height sized for four choices and the replace question; checked at 1366 by 800 in Step 20 | no |
| The plan, the design and the harness are uncommitted | A builder in a worktree sees none of them | Commit `docs/plans/`, `docs/plan-review/`, `docs/parent-redesign/` (without scratch data; pictures are ignored by `.gitignore`) and the `plan.md` edit together | yes, before issue publication |
| Real idea quality and real waits were not covered by the walk | Surprises at the play test | M3 with real providers | no |

Open questions: none that block. The operator may later change the 20 s floor, the 60 s age and the
pace presets.

## 9. Testing Strategy

- Narrow: pytest per touched module; vitest per touched component. Tests use fake providers and
  `DND_DISABLE_AUDIO=1`.
- Through the production caller: server changes are asserted through the FastAPI app
  (`GET /api/sessions/current`, `GET /api/child/view`, the changed routes, the WebSocket), and page
  changes through the rendered parent or child app.
- The approval gate is asserted in every step that adds a way for content to appear (Steps 18, 23,
  24, 25, 27, 30, 37): unapproved content is absent from every child view.
- End to end: Step 20's layout check and M3 use the demo server; M3 also uses real providers.
- Commands (from `AGENTS.md`, `pyproject.toml` and `frontend/package.json`):
  - `uv run mypy src`
  - `uv run ruff check .`
  - `uv run ruff format --check .`
  - `uv run pytest` with `DND_DISABLE_AUDIO=1`
  - in `frontend/`: `npm run typecheck`, `npm run test -- --run`, `npm run build`
- Triggered obligations: background behaviour (the standing suggested set, the picture timer) gets
  the 15-minute observation in M3; compatibility is "old event logs still fold", asserted in Steps
  23, 24 and 36; there is no deployment seam and no data migration (new fields are additive, no
  stored file changes shape).
