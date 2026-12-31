# Walker B: the Play page (P6, P7, P8, P9, P10, P15)

Walked 2026-12-30 on the real built pages (demo server, port 8446, scratch data), parent window
1366x800, two paired child tablets (820x1180) for Child A ("Pip the Brave") and Child B ("Tumble").
Real clicks and typing through Playwright. Canned parts: suggestions (about 2 s per card), pictures
(about 2 to 9 s here, about 50 s with the real tool); the microphone is disabled in the harness, so
transcript lines were fed through the replay route.

## Summary

1. Every tool on the Play page works, but the page is one long column of always-open editors
   (3,000 to 3,300 px at 1366 wide, about four windows; 4,100 px on a tablet).
2. The glance test fails: from the top window **none of the six questions can be answered cleanly**
   (0 of 6 clear, 2 partial). Scene, picture, buttons and picks, and turn sit 1,300 to 3,200 px down.
3. Suggestion cards sit at the very top and keep arriving and expiring, so the whole page jumps under
   the parent's cursor (seen 3 times without any scrolling). Cards offer only "Approve": no
   "throw away" and no "edit before use".
4. Pictures waiting for approval have no title, no scene and no age. "Making 1 picture..." shows no
   elapsed time, and a picture nobody asked for arrived with no signal.
5. The microphone state reads both ways: the button says "Pause microphone" while the status says
   "Not listening", and pausing did not change the status line. A parent cannot tell "paused" from
   "broken".

## Per workflow

| Id | Result | Clicks | Fields | Scrolls | Waits | Top friction |
|---|---|---|---|---|---|---|
| P6 | done | 6 (Start, Set scene, Set activity, Add NPC, Add enemy, Set scene again) | 8 | 0 in this run (the page opened already scrolled 375 px down). From the top, Enemies is at about y=1040, so 1 | none | Nothing says what the children see now. The old activity stays after a scene change. The scene label "(the children see the title)" is false once a picture is up |
| P7 | done with trouble (stuck on edit and throw away; read the source) | 4 (Suggest now, Send note, Approve, Show buttons) + 3 failed attempts | 5 (note + question + 3 choices, retyped) | 2 (up to the cards that landed above the window; down to Action buttons at y=1517) | about 2 s to the first card; throwing a card away means waiting out its 120 s countdown | No dismiss, no edit. Cards push the page around. The stale "Suggestions requested." never clears |
| P8 | done with trouble | 3 (Picture now, Approve, Reject) | 0 | 2 ("Picture now" at y=1511; the second pending picture pushed below the window by new cards) | 2 to 9 s here (about 50 s real), with no timer shown | Pending pictures carry no title, scene or age. An unrequested picture arrived silently. "On the children's screens now" is uncaptioned at y≈2300 |
| P9 | done with trouble | 7 (Settings, 3 slider drags, model menu, Save, Settings again to close) | 0 | 1 (Settings sits at the top, y=-1351 from where play was happening) | none | 129 px sliders for 30 to 600 s produce 201 / 39 / 204. Pause suggestions and pictures are hidden in Settings. Unclear whether a change applies to this session or to all sessions |
| P10 | done with trouble ("hears the room" proven only through a replayed line) | 2 (Pause, Resume) + 2 Dismiss for the stacked notices | 0 | 0 at the top; 1 from anywhere lower (the mic sits at y=157) | none | The status line read "Not listening" before and after the pause, while the button said "Pause microphone". Each toggle adds another "Not listening" notice |
| P15 | could not do it | 0 (one screenshot, no scroll) | 0 | 0 | 0 | 0 of 6 clearly answerable from one window, 2 partial (see below) |

### P15 glance test, busy state, one 1366x800 window, no scrolling

State built first: buttons up ("How do you cross the wobbly bridge?"), Child A has picked, Child B
has not, an encounter is running (Pip's turn), two pictures are waiting for approval (one more was
being made a moment earlier), suggestion cards are waiting, and seven transcript lines are on screen.
Screenshot: `P15-01-glance-1366x800.png`.

| Question | Answerable from the window? | Where the answer really is (page y, px) |
|---|---|---|
| What scene do the children see? | No | Scene card at y=1322. Even there it misleads: the children see the picture, not the title (Bug 1) |
| What picture? | No | "On the children's screens now" at y=2299, with no caption |
| What buttons are up, and who has picked? | No | Picks at y=3205 (the last panel on the page) |
| Whose turn is it? | No | "Current turn" at y=2725 |
| Is anything waiting for me? | Partial: two suggestion cards show at the bottom edge; the 2 pending pictures (y=1936) do not; nothing counts them | Spread across 3 places |
| Is the microphone on? | Partial and contradictory: "Pause microphone" (implies on) above "Not listening" and two "Not listening" notices | Top, y=157 |

The top window spends its space on the header, a mostly empty Settings row, the transcript list (it
grows; up to 100 lines are kept) and stacked notices. The play page itself starts at y≈535.

## Friction findings

1. **P15, high.** The six glance answers are spread over 3,200 px. None of scene, picture, buttons and
   picks, or turn is visible in the first window, and no scroll position shows all six.
   `P15-01-glance-1366x800.png`, `P8-05-full-page-after-pictures.png`.
2. **P7 and P8, high.** The page moves by itself. Suggestion cards are the first block of the page, so
   every card that drips in or expires shifts everything below it. scrollY went 375→533, 0→458 and
   1122→956 with no input from the parent, and buttons can move under the pointer mid-click. Approving
   the wrong card would put the wrong thing in front of the children.
   `P7-02-suggestion-arrives-off-screen.png`, `P7-06-page-jumped-after-approve.png`.
3. **P7, high.** Cards have only "Approve <title>". There is no "Not now / throw away" and no "Edit".
   Throwing a card away means letting its 120 s countdown run out while it keeps taking space. Editing
   means retyping the card by hand into another panel: for an action set, 1 scroll and 4 fields in
   Action buttons. The backend has only `suggest-now`, `steer` and `approve` routes (`src/dnd/api/play.py:344-370`).
   `P7-05-cards-approve-only.png`.
4. **P7, medium.** Approving an action-set card shows it to the children at once, to everyone. There is
   no preview, no "for whom", and it ignores the turn-based "For" default the hand editor uses. A card
   the parent has already retyped and used stays offered, so one stray click replaces the edited
   buttons on the children's screens.
5. **P7, medium.** There is no signal when a suggestion arrives. The parent works lower on the page
   (scene editors, action buttons, picks), and cards appear above the window. The status text
   "Suggestions requested." stays after the cards have come (seen 2 minutes later).
   "Steering note saved." stays as well. The sent note vanishes from the field, and nothing shows
   which note is in force.
6. **P7, low.** Card labels are developer-style: "action set | 112s left", "npc". The countdown in
   seconds is noisy. One "Suggest now" kept cards coming: 8 or more in about a minute, which crowds
   out everything else (demo pacing).
7. **P8, high.** Pending pictures carry no title, no scene and no request time. "Making 1 picture..."
   has no elapsed time; the real tool takes about 50 s, so the parent will wonder whether it is stuck.
   A picture made automatically after the scene change appeared in the pending list with no notice,
   and the parent cannot tell which pending picture is the one they asked for.
   `P8-03-pending-pictures-pushed-down.png`.
8. **P8, medium.** Every picture renders at about 390x260, and the same picture can appear three times
   (shelf, pending, "On the children's screens now"). That alone adds about 900 px of height.
   "On the children's screens now" has no caption and sits below the window.
9. **P8, low.** The heading "Picture shelf" is immediately followed by the heading "Prepare shelf
   pictures". The pre-play preparation box (a lobby tool) takes space mid-play. The shelf list shows a
   stray bullet beside the picture.
10. **P6, medium.** The Scene card says "(the children see the title)", but once any picture is
    approved the child screen shows only the picture, not the title (Bug 1). After a scene change the
    children keep seeing the previous scene's picture, and nothing on the parent page warns about the
    mismatch. `P15-03-childA-no-scene-title.png`.
11. **P6, medium.** Setting a new scene leaves the old activity ("Find the secret knock") in place,
    along with the NPC and enemy lists, without asking. The Activity card does not say whether
    children see it (they do not).
12. **P6, low.** "The story so far" is the heading over current-state editors (seed, scene, activity,
    NPCs, enemies), not the story. The adventure seed takes a full card mid-play.
13. **P6, low.** The Play page opens at the scroll position the lobby had (375 px down, because Start
    is at the bottom of the lobby). The header and microphone start off-screen.
14. **P6, low.** Every editor is permanently open (2 fields + 1 button, 4 times on the left), which
    adds height all through play. Enter does submit (good), but nothing hints at it.
15. **P9, medium.** Settings expands inline at the top and pushes play down. It needs "Save" and then
    another click on "Settings" to close. Sliders are 129 px wide for 30 to 600 s with step 1 (about
    4.4 s per pixel) and have no number field, so a drag gives values like 201 / 39 / 204. It is not
    said whether this changes the session or the default. "Seconds between pictures" does not say it
    means automatic pictures. Pause suggestions and Pause pictures, the real "slow down" switches,
    exist only in this panel. `P9-01-settings-panel.png`.
16. **P10, high.** The microphone state is contradictory. The button label follows the pause flag
    only, and the status follows the server. In the harness (audio off) that read "Pause microphone"
    over "Not listening" from the start, and pausing did not change the status line at all. The same
    contradiction appears in real play whenever the microphone or model fails ("Not listening. Check
    microphone and models." under a "Pause microphone" button). There is no level meter, no "last
    heard 3 s ago" and no colour. `P10-01-mic-paused.png`.
17. **P10, medium.** Every pause or resume adds a "Not listening" notice with its own Dismiss button.
    They stack (2 after one round trip) and push the play page down further.
18. **P15, medium.** The live transcript list sits above the play page and grows (the server keeps
    the last 100 lines, `src/dnd/audio/pipeline.py:63`). Seven lines cost about 130 px; a long session
    would push the play page off the first window entirely.
19. **P11-adjacent, low (good default, invisible).** During an encounter the Action buttons "For"
    menu silently switches to the child whose turn it is, and it resets any manual choice when the
    turn moves.
20. **Tablet (820x1180), low.** The Play page becomes one column, 4,098 px tall (about 3.5 screens),
    with no horizontal overflow. Nothing breaks, but the glance answers end up even further apart.
    `P15-05-tablet-820-full.png`.
21. **Side observation (lobby, for C1), medium.** After both children paired, the lobby still said
    "p1: Child A (not paired)" and "No device yet" (checked again 2.5 s later). The child devices
    showed their characters correctly. Not traced.

## Bugs

1. **The scene label promises something the child screen does not do.**
   `frontend/src/parent/components/StatePanel.tsx:96` always shows "(the children see the title)".
   `frontend/src/child/App.tsx:160-167` shows the title only when there is no main picture. Repro:
   set a scene, approve any picture, set a new scene: the child screen shows the old picture and no
   title.
2. **The microphone button and status can contradict each other.**
   `frontend/src/parent/components/MicPause.tsx:14` derives the label from `paused` alone.
   `frontend/src/parent/components/TranscriptPane.tsx:34` shows "Not listening" when paused,
   otherwise the server status. Repro (harness, audio off, or a real microphone failure): open Play;
   the button says "Pause microphone" while the status says "Not listening"; pausing leaves the
   status unchanged.
3. **Stale steering feedback.** `frontend/src/parent/components/SteerBox.tsx:26` sets
   "Suggestions requested." or "Steering note saved." and never clears it. It stays on screen after
   the cards arrive and after they expire.
4. **An approved AI action set ignores targeting.** `src/dnd/ai/suggester.py:291` calls `decide_show`
   with no `for_seat`, so an AI action set always goes to everyone, even during an encounter where the
   hand editor would default to the turn-holder. Needs a wire change if the card should carry a
   target.
5. **The lobby pairing status does not refresh** after a child device pairs (finding 21). Observed,
   not traced.

## Proposals (ranked)

1. **A fixed "Now" bar at the top of Play, always visible, never scrolling.** One row, about 90 px:
   scene title, with a small thumbnail of the picture actually on the children's screens (captioned
   with its title) · buttons up: question, plus a dot per child (picked / not yet), tap to open
   Picks · turn: "Pip's turn" with Next · a waiting count ("3 ideas · 2 pictures") · a microphone pill
   (green "Hearing the room, last line 4 s ago" / grey "Paused" / red "Mic problem"). It answers all
   six P15 questions in one glance (0/6 → 6/6) and replaces the separate transcript status, notices
   and headings. Frontend only. Helps P15, P6, P8, P10 and C-series watching.
2. **Move suggestions and pending pictures into one right-hand "Waiting for you" tray (inbox) with
   fixed-size rows, newest at the bottom, never above the work area.** The page stops jumping
   (finding 2). Each row gets three one-tap actions: **Use** · **Edit** (opens it prefilled in the
   matching editor: scene, activity, NPC, enemy, action buttons, then the normal Set/Show) ·
   **Not now** (removes it). Rows show a plain kind ("Scene idea", "Buttons idea", "Picture for:
   The Glowing Cave, 0:35") instead of "action set | 112s left"; expiry becomes a quiet fade bar. P7
   goes from 4 clicks + 5 fields + 2 scrolls + a 120 s wait to 4 clicks (Use, Edit → change one word →
   Show, Not now) + 1 field + 0 scrolls. "Not now" needs a backend route (dismiss, which could also
   tell the suggester what was unwanted); "Edit" is frontend only if it just prefills the editor.
   Keep the approval gate: Use and Edit both still need the parent's tap.
3. **Pictures in the tray: small thumbnails (about 160 px) with title, scene and a running timer for
   ones being made ("Making 'The Glowing Cave'... 0:42").** Tap a thumbnail to enlarge. Mark
   automatic ones "(auto)". Approve / Reject stay. P8 drops to 0 scrolls and the parent knows how
   long it has been. A per-picture title for "Picture now" needs the pending-picture record to carry
   its prompt or scene title (check the wire; a backend change if absent).
4. **Collapse the editors.** Scene, Activity, NPCs and Enemies become one "Story" card showing the
   current values; tapping a value or "+ add" opens the two-field form inline, and Enter submits. On a
   scene change, offer "Clear activity?" as a one-tap chip. P6 keeps the same 6 clicks and 8 fields
   but loses about 400 px of height and the scroll to Enemies. Rename "The story so far" to "Story
   now"; move the adventure seed into a tap-to-show line.
5. **Microphone as one honest control.** A single toggle whose label and colour come from the server
   status, not the wish ("Listening" / "Paused" / "Not working: check microphone"), plus the last
   heard line and its age. No notice per toggle; the pill already says it. Fold the transcript list
   into a collapsed "What I heard" drawer (last 3 lines visible). P10 becomes 2 clicks and 0 dismisses,
   with certainty. Frontend only (the status already exists on the transcript route).
6. **Pacing as presets, on the Play page.** One "Ideas: Calm · Normal · Busy · Off" switch and one
   "Pictures: Off · On request · Auto" switch in the tray header, applied instantly with no Save.
   Precise sliders, models and the summary model stay in Settings, as a drawer or modal, with number
   inputs and a "this session / default" line. P9 goes from 7 clicks + 1 scroll with odd values to 2
   to 3 taps. Frontend only if presets map onto the existing settings values.
7. **Move "Prepare shelf pictures" to the lobby**, and show the shelf on Play as a thumbnail strip
   (one row, "Show" on tap). That saves about 500 px and helps P5 and P8. Frontend only.
8. **Picks and buttons together, next to the Now bar's button summary.** The hand editor becomes a
   compact "New buttons" form (question + chips for choices + For). "Use as outcome" and Resolve stay.
   An AI action set's "Edit" (proposal 2) opens this same form prefilled, so targeting works for AI
   ideas too (fixes Bug 4 without a wire change).
9. **Open Play scrolled to the top**, and keep the Now bar sticky so the scroll position stops
   mattering. Frontend only.

What must be visible at a glance during play: scene, the picture on the children's screens, buttons
up and who has picked, whose turn, the waiting count, and microphone health (the Now bar). One tap
away: the waiting tray items, the story editors, the buttons form, encounter controls, the shelf
strip and pacing presets. On another page or in the lobby: shelf preparation, models and exact
pacing numbers, and the adventure seed details.

## Keep

- The approval gate itself: nothing appeared on a child screen until the parent tapped. Unapproved
  cards and pictures never showed on the children's tablets.
- Enter submits the scene, activity, NPC and enemy fields; the forms are short (title + private
  detail).
- "Detail (only you see it)": a clear, reassuring private field.
- The card content (title, one line, choices listed) reads well and is quick to judge.
- "Approve (show the children)" and "Reject (delete)": plain words that say exactly what will happen.
- "On the children's screens now": the right idea, it only needs to be small and at the top.
- The steering note plus "Suggest now" pair, and the plain sentence explaining what pausing
  suggestions does.
- The turn-based default for "For" during an encounter (make it visible).
- The server refuses transcript lines while paused (409 `mic_paused`): pause really is pause.
- The child screen: big picture, big read-aloud buttons, the tick on the picked choice, "Your turn" /
  "Pip the Brave's turn".

Evidence: `docs/parent-redesign/evidence/walker-b/` (11 screenshots).
