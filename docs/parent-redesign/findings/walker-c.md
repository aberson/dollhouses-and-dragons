# Walker C: encounter, ending, recovery, and the whole ten-minute session

Walker: `walker-c`. Workflows: P11, P12, P13, C13. Demo server on port 8451 with a fresh scratch data
folder. Parent at 1366x800, two child tablets at 820x1180, all driven by real clicks and typing through
Playwright. Each next action was chosen from the screen. I read the source only afterwards, to explain
the bugs. Screenshots are in `docs/parent-redesign/evidence/walker-c/`.

## Summary

1. Every tool worked and the whole session could be done (C13: 53 parent inputs, 10 scrolls, 21 eye jumps, 21 s of waiting). Most of the effort went into finding things on the page and keeping track of where things were.
2. The play page is one column of cards, 3,169 px tall (four screens). Suggestions are at the top and Action buttons and Picks are at the bottom, so every round of choices crosses the page. Picture, suggestion and banner arrivals also push the controls down while the parent is using them.
3. A lot of important state is never shown: the lobby still says "not paired" after a device is paired (a bug), Resolve moves the encounter turn on without saying so (so Next turn skipped the goblin), suggestions expire off-screen, and the outcome text a parent types is never shown again.
4. Ending and restarting take more steps than they should: End session ends at once with no confirmation, the next session is named "Session 1" again, players and seed are not carried over, both devices must pair again, and the saved-character chip sits in the wrong place.
5. Recovery after a closed tab is good: sign in again and the full play state comes back. The fix is mostly frontend: a one-screen layout with fixed regions ("now" / "do" / "waiting"), merging Picks into the buttons card, a clearer encounter, and a "same as last time" next session.

## Per workflow

| Id | Result | Clicks | Fields | Scrolls | Waits | Top friction |
|---|---|---|---|---|---|---|
| C13 | done with trouble | 34 (1 dead) | 19 | 10 | 2 (13 s, 8 s) | The play page is 4 screens tall: every round goes from the top (suggestions) to the bottom (buttons/picks), and the controls keep moving down. 21 eye jumps. |
| P11 | done with trouble | 13 | 5 | 3 | 0 | Resolve moved the turn on without saying so, so the next "Next turn" skipped the goblin. There is no round number and no way to go back. The goblin has to be added in a different card first. |
| P12 | done with trouble | 5 (incl. End session) | 5 | 1 | 0 | The next session defaults to "Session 1", no seed, no players. Characters must be typed again (autocomplete is hidden). Devices must pair again before play. |
| P13 | done | 4 (1 click + 2 Enter + reopening the address) | 3 | 0 | 0 | The wrong-PIN message reads "Wrong PIN (wrong PIN; 4 attempts remaining)". A half-typed outcome is lost. Otherwise the recovery is clean. |

Counting rules: a click is any button, checkbox or Enter key. A field is one text box typed. A scroll is
counted each time the target was outside the 1366x800 window. An eye jump is a move to a different region
or card that is more than about 250 px away, or a target that moved since the last look. Child-device actions
(typing pairing codes, picking) are listed but not counted as parent actions. P11 was done as the
encounter inside C13 (Child A, Grumble the Sock Goblin, Child B; two rounds). Its numbers are the C13
timeline rows 40-59.

### C13 timeline (one go, from "Create session" to "End session")

Elapsed time at automation speed: 477 s. A real parent who is talking and watching two children would take
several times longer.

| # | Parent action | Where on the page | Scroll? | Eye jump? |
|---|---|---|---|---|
| 1 | Click Create session | Setup form, bottom | no | no |
| 2 | Type child label "Child A" | Lobby, Add a player form (middle) | no | yes: new page |
| 3 | Type character name "Pip the Brave Mouse" | same row | no | no |
| 4 | Click Add player | same row | no | no |
| 5 | Type child label "Child B" | Add a player form, now ~190 px lower (pushed down by the new card) | no | yes: the target moved |
| 6 | Click Add player (no name) | same row | no | no |
| 7 | Type character name "Luna Sparklehoof" | inside Child B's card (same label "Character name" as the add form) | no | no |
| 8 | Click Set | Child B card | no | no |
| 9 | Click Show code (Child A) | Pair devices section, below the fold | yes | yes |
| - | (Child A tablet: types code, Go. It shows "Pip the Brave Mouse".) | child device | | |
| 10 | Click Show code (Child B) | Pair devices, pushed further down by an AI character card and an error banner that appeared in the meantime | yes | no |
| - | (Child B tablet: types code, Go. It shows "Luna Sparklehoof".) | child device | | |
| 11 | Look over at Child B's tablet, because the parent page still says "p2: Child B (not paired)" | off-screen | no | yes |
| 12 | Wait for the parent page to show "paired": it never did | lobby | | 13 s |
| 13 | Click Start | lobby, very bottom | yes | yes |
| 14 | Type scene title "The Castle Gate" | Play page, Scene card (left). The page opened already scrolled down, so the top was hidden | no | yes: new page |
| 15 | Type scene detail | Scene card | no | no |
| 16 | Click Set scene | Scene card | no | no |
| 17 | Click Picture now | Pictures card, right column | no | yes: column switch |
| 18 | Wait: "Making 1 picture..." with no timer and no subject | Pictures card | | 8 s |
| 19 | Click Approve (show the children) | the picture grew the card | no | yes |
| 20 | Type round 1 question | Action buttons card, pushed below the fold by the picture shelf | yes | yes |
| 21-23 | Type choices 1, 2, 3 | Action buttons | no | no |
| 24 | Click Show buttons | Action buttons | no | no |
| - | (Children pick different choices.) | child devices | | |
| 25 | Look: read both picks | Picks card, below the fold under the form | yes | yes |
| 26 | Type "What happens" | Picks card | no | no |
| 27 | Click Resolve | Picks card | no | no |
| 28 | Click "Approve How do you cross the bridge?" (round 2 from a suggestion) | Suggestions, top of the page, about 1,800 px up | yes | yes |
| - | (Children pick.) | | | |
| 29 | Click Use as outcome ("Ask the snail") | Picks card, bottom of the page | yes | yes |
| 30 | Click Resolve | Picks card | no | no |
| 31 | Type round 3 question | Action buttons (just above) | no | yes |
| 32-33 | Type choices 1, 2 | Action buttons | no | no |
| 34 | Tick "Quick action" to find out what it does (nothing visible changes) | Action buttons | no | no |
| 35 | Click Show buttons | Action buttons | no | no |
| - | (Children pick.) | | | |
| 36 | Look: check the picks | Picks | no | no |
| 37 | Click Resolve with "What happens" empty: dead click (greyed, no reason given) | Picks | no | no |
| 38 | Click Use as outcome | Picks | no | no |
| 39 | Click Resolve | Picks | no | no |
| 40 | Look: the Encounter card offers only the two children, so hunt for where to add the goblin | right column, then left | no | yes |
| 41 | Type enemy name "Grumble the Sock Goblin" | Enemies card, left column, higher up | yes | yes |
| 42 | Type enemy detail | Enemies card | no | no |
| 43 | Click Add enemy | Enemies card | no | no |
| 44 | Click "Add Pip the Brave Mouse" | Encounter card, right column, lower down | yes | yes |
| 45 | Click "Add Grumble the Sock Goblin" (the buttons shift left after each add) | Encounter | no | no |
| 46 | Click "Add Luna Sparklehoof" | Encounter | no | no |
| 47 | Click Start encounter | Encounter | no | no |
| 48 | Type question ("For" had already switched to "Child A only", which is good) | Action buttons | no | yes |
| 49-50 | Type choices 1, 2 | Action buttons | no | no |
| 51 | Click Show buttons | Action buttons | no | no |
| - | (Child A picks.) | | | |
| 52 | Click Use as outcome | Picks, below the fold | yes | yes |
| 53 | Click Resolve: the server also moves the turn to the goblin, and nothing on the page says so | Picks | no | no |
| 54 | Click Next turn (meant: Pip to goblin). It went from goblin to Luna, so the goblin's turn was skipped | Encounter card, back up | no | yes |
| 55 | Click Next turn (Luna to Pip, round 2) | Encounter | no | no |
| 56 | Look: confused. There is no round number and no back button | Encounter | no | no |
| 57 | Click Next turn (Pip to goblin). The card had moved ~320 px down because an automatic picture arrived above it | Encounter | no | yes: the target moved |
| 58 | Click Next turn (goblin to Luna) | Encounter | no | no |
| 59 | Click End encounter | Encounter | no | no |
| 60 | Click End session (small button, bottom-left corner, no confirmation) | page bottom-left | no | yes |

**Totals for C13:** 34 clicks (1 of them dead), 19 fields typed, 10 scrolls, 21 eye jumps, 5 pure "look
and find" moments, 2 waits (13 s + 8 s = 21 s). That is 53 inputs plus 10 scrolls, about 63 physical parent
actions. The children did 2 pairing-code entries (4 actions) and 7 picks.

## Friction findings

1. **C13, P11, P15. The play page is four screens tall, and a round of choices crosses all of it.** At 1366x800
   the play page is 3,169 px tall. Suggestions are at the top. Scene, activity, NPC and enemy editors fill the left column.
   The picture shelf, shelf preparation, pending pictures, encounter, action buttons and picks are stacked in the right
   column. Picks are the very last card. In C13, 10 of the 63 physical actions were scrolls and there were 21 eye
   jumps. A suggested action set (top) is resolved at the bottom, about 1,800 px away. Evidence:
   `C13-23-full-page-3169px.png`. Severity: high.
2. **C13, P11. The controls move while the parent is using them.** In the lobby, an AI character card and an
   error banner pushed the player cards and pairing codes ~250 px down between two clicks. Approving a picture
   added a large shelf image that pushed the right column ~300 px. An automatic picture that arrived mid-encounter moved
   the Encounter card ~320 px between two "Next turn" clicks. Adding a player moves the Add-a-player form down. With the
   parent looking away to talk to the children, every return to the screen means hunting again. Evidence:
   `C13-07-pairing-stale-and-layout-shift.png`, `C13-13-picture-approved-shelf-push.png`. Severity: high.
3. **P11. Resolve moves the turn on without saying so, so the parent skips the goblin.** When the buttons were for
   the child whose turn it is, Resolve also advances the turn (server `decide_resolve`). Nothing on the page says the
   turn moved, so the parent's natural next action ("Next turn") moves it again. In my walk the goblin's turn was
   skipped. There is no back button, no round number, and the current actor is only bold text above a plain list.
   Evidence: `P11-03-encounter-running.png`. Severity: high.
4. **C13. The lobby says "not paired" after the device is paired.** Child B's tablet showed "Luna Sparklehoof",
   but the parent lobby still said "p2: Child B (not paired)" and "No device yet" 13 s later, with the used code still on
   screen. Child A's status only flipped when Child B paired. The parent has to look at each tablet to know.
   Evidence: `C13-07-pairing-stale-and-layout-shift.png`. Severity: high. (See Bug 1.)
5. **C13. Suggestions expire out of sight.** While working at the bottom of the page (buttons and picks) the parent
   cannot see the Suggestions area at the top, and nothing else on the page says "N waiting". Cards count down
   ("117s left") and vanish unseen. The pile grew to 8 cards (~700 px). It re-offered things already used or
   already added (Grumble after I added him by hand, "How do you cross the bridge?" after I used it), though the
   repeats may be partly the demo's rotating canned batches. Evidence: `C13-23-full-page-3169px.png`. Severity: high.
6. **C13. End session is one click, with no confirmation and nothing marking it as final.** It is a small plain button
   at the bottom-left corner. One click ends the session at once, and both tablets drop to "Type the code".
   Evidence: `C13-23-full-page-3169px.png` (bottom-left). Severity: high (cannot be undone).
7. **C13. Resolving takes 2-3 actions, and the outcome then disappears.** Resolve is greyed until "What happens"
   has text, and no reason is shown (my dead click, row 37). "Use as outcome" is the fast path but you have to
   discover it. Once resolved, the outcome text is not shown anywhere on the parent page ("The story so far" is
   only the seed plus current scene and cast). Evidence: `C13-22-resolve-disabled-no-reason.png`. Severity: medium.
8. **C13. The play page opens already scrolled down.** Clicking Start (at the bottom of the lobby) opens the
   play page at the lobby's scroll position, so the header, transcript and suggestions are off-screen when play
   begins. Evidence: `C13-10-play-lands-scrolled-down.png`. Severity: medium.
9. **P11. Enemies must be added in a different card before they can join an encounter.** The Encounter card lists
   only the children. The goblin must first be added in the Enemies card (left column, higher up), which only then
   gives an "Add Grumble" button in the Encounter card. Nothing says so. Evidence: `P11-02-turn-order-built.png`.
   Severity: medium.
10. **C13. "Quick action" is unexplained.** Ticking it changes nothing visible. The source shows it means "these
    buttons don't use up the turn" (in an encounter). Outside an encounter it does nothing. Severity: medium.
11. **C13. Picture waiting state is thin, and the approved picture is shown twice.** "Making 1 picture..." has no
    timer and doesn't say what the picture is of. The arriving picture has no caption until it lands on the shelf
    as "Show The Castle Gate". Once approved, the same large picture appears twice (Picture shelf and "On the
    children's screens now"). Evidence: `C13-13-picture-approved-shelf-push.png`. Severity: medium.
12. **C13, P11. Automatic pictures add work in the middle of things.** With the default 60 s interval, a picture
    was requested and arrived mid-encounter. It needed an approve or reject the parent never asked for, and it moved
    the encounter controls. Severity: medium.
13. **C13, P12. Error banner in developer language that stays on screen.** "Could not use the text provider's suggestions."
    appeared in the lobby while suggestions *were* arriving. It stayed across lobby, play and the next setup page
    until it was dismissed or the page reloaded. In the demo it was triggered by an off-phase card in a canned batch.
    A real model reply with one stray card triggers it the same way. Evidence: `C13-07-pairing-stale-and-layout-shift.png`.
    Severity: medium.
14. **P12. The next session starts from scratch.** "Set up the next session" opens the full setup form with
    the name "Session 1" again, an empty seed, and the story summary gone. The lobby has no players. "Child A" and
    "Child B" and both character names must be typed again. Saved characters exist only as hidden browser
    autocomplete. Evidence: `P12-01-next-session-defaults.png`. Severity: medium.
15. **P12. The saved-character chip is in the wrong place.** After seating Child A, "Saved characters: Luna
    Sparklehoof" appears *inside Child A's card*. Tapping it would change Child A's character rather than seat
    Child B. Evidence: `P12-04-saved-character-on-wrong-card-tablet.png`. Severity: medium.
16. **P12, C10. Pairing again every session.** Every session end sends both tablets to "Type the code", so each
    new session costs 2 Show code clicks plus 2 code entries before Start. The security model stays, but the codes
    could appear automatically. Severity: medium.
17. **C13. Developer labels and contradictions.** "p1: Child A" and "p2: Child B" seat ids. "Pause microphone" is
    shown next to "Not listening". The Steering note and Suggest now row sits directly under Add player with no
    heading, so it reads as part of the add-player form. Evidence: `C13-09-play-first-view.png`. Severity: low.
18. **P11. Building the turn order.** The Add buttons shift left after each add, so a different name ends up
    under the cursor. There is only "Earlier" (no "Later"). Fine for three participants. Evidence:
    `P11-02-turn-order-built.png`. Severity: low.
19. **C13 (child screen). The scene title disappears once a picture is shown.** Before the picture, Child A's tablet
    showed "The Castle Gate". After the approved picture it showed only the picture, which the early reader may
    miss. Severity: low.
20. **P13. Duplicated wrong-PIN wording.** "Wrong PIN (wrong PIN; 4 attempts remaining)." Otherwise good: the field
    clears, attempts left are shown, Enter submits. Evidence: `P13-04-wrong-pin-message.png`. Severity: low.
21. **P13. A half-typed entry is lost on reload.** A typed but unsent "What happens" was gone after signing in
    again. Severity: low.
22. **Tablet (820x1180).** The play page becomes one column 2,386 px tall with Picks at the very bottom (~2,150 px).
    There is no horizontal overflow. The lobby and setup fit and work. Severity: medium (the same problem as finding 1).

## Bugs

1. **Lobby pairing status is not live.** To reproduce: lobby with two players, click Show code for both, pair
   Child A's device. The parent page still says "(not paired)" and "No device yet". Pair Child B: A flips to
   "(paired)", and B stays "(not paired)" indefinitely until some other event happens. The used codes stay on
   screen. Cause: `POST /api/auth/pair` (`src/dnd/api/auth.py:324-377`) issues the child token but publishes no
   WebSocket topic. The parent's `paired_seats` (`src/dnd/api/sessions.py:71`) is only re-read when an unrelated
   event makes the parent re-fetch. Fix needs a **backend/wire change**: publish a refresh topic on a successful pair.
2. **Resolve then Next turn advances the turn twice, and nothing shows it.** To reproduce: start an encounter with
   Child A, an enemy and Child B. On Child A's turn show buttons for Child A, the child picks, the parent resolves,
   then clicks Next turn. The current turn becomes Child B and the enemy's turn is skipped. Cause:
   `decide_resolve` adds `turn_advanced` when the buttons were for the current actor (`src/dnd/api/play.py:232-237`),
   and `EncounterPanel` (`frontend/src/parent/components/EncounterPanel.tsx:51`) shows no message about it. The
   auto-advance may be intended, but showing nothing is the defect.
3. **Every new session is named "Session 1".** `DEFAULT_FORM.name = "Session 1"`
   (`frontend/src/parent/pages/Setup.tsx:40`). If the parent doesn't notice, the campaign gets two "Session 1"s.
4. **Doubled wrong-PIN wording.** `frontend/src/parent/components/pinForm.ts:102` wraps the server message, which
   already says "wrong PIN", in `Wrong PIN (...)`.
5. **The play page inherits the lobby's scroll position.** Nothing resets scroll when the page changes from lobby to
   play (`frontend/src/parent/App.tsx:165-199`), so play opens mid-page.
6. **The error notice fires even when valid suggestions arrive.** `parse_batch` flags the whole batch as `invalid`
   if any one card is off-phase, and `tick` then publishes the notice (`src/dnd/ai/suggester.py:91-97`, `194-197`)
   even though the valid cards are delivered. The parent sees a failure message for a partial success. (Possibly
   made worse by the demo's canned lobby batch.)
7. **Suggestions repeat items already approved or already present** (seen: an enemy already added by hand, an action
   set already used). `parse_batch` has no check against the current state (`src/dnd/ai/suggester.py:66-98`). In
   the demo this is partly the rotating canned batches, so treat it as "needs confirming with the real provider".

## Proposals (ranked)

1. **One-screen play layout with three fixed regions and no page scroll at 1366x800.**
   - **Now** (narrow strip, always visible): scene title, a thumbnail of the picture on the children's screens, the buttons that
     are up with one ✓ per child as they pick, the turn and round, the microphone state, and a "waiting: 2 ideas, 1 picture" count.
   - **Do** (centre): the one thing the parent is doing right now: the button composer, which becomes live picks
     once shown, or the encounter turn controls while an encounter is running.
   - **Waiting** (right): a compact list of suggestions and pending pictures, newest on top, each with one-tap
     Use, Edit or Dismiss.
   - Scene, activity, NPC and enemy editors move into a "Story" drawer or tab, and shelf preparation moves to the lobby.

   Helps C13, P11, P15, P6-P8, C2-C8. C13 estimate: 10 scrolls go to 0 and 21 eye jumps to about 6. Frontend only.
2. **Keep the layout still.** New suggestions, pictures and notices go into the Waiting list with a count badge and
   never get inserted above controls. The picture slot has a fixed size, and nothing pushes the Do region. Helps
   C13, P11, P8. Frontend only.
3. **Merge Picks into the buttons card, with "Go with this" on each pick.** Once buttons are up, the composer
   turns into the picks view. Each choice row shows who picked it and a "Go with this" button that resolves with
   that outcome in one tap. "Done" without text is also allowed. Resolving drops from 2-3 actions to 1, and the
   last outcome stays visible as a line in Now ("Last: Ask the snail"). Helps C13, C2, C8, P11. Allowing an empty
   outcome **needs a backend change** (`clean_text` on the outcome). Using "Go with this" alone is frontend only.
4. **A clearer encounter.**
   - Show "Round 2 · Grumble's turn" and highlight the current row.
   - After an auto-advancing Resolve, show a line "Pip's turn done, now Grumble".
   - Label the button with the next actor ("Next: Luna").
   - Add a one-step "Back".
   - Let the parent type a creature name directly in the turn-order picker (adds the enemy and puts it in the order).
   - Pause automatic pictures during an encounter.

   Helps P11, C7, C13. P11 estimate: 13 clicks + 5 fields + 3 scrolls drop to about 11 clicks + 1 field + 0
   scrolls. "Back" and pausing automatic pictures **need backend changes**. The rest is frontend.
5. **A lobby built from seats.**
   - Pre-make one row per player ("Child A", "Child B" from the player count), each with this seat's
     saved-character chips (fixing finding 15).
   - Show pairing codes automatically for every unpaired seat.
   - Update "paired ✓, showing Pip" live (needs Bug 1's **backend** publish).
   - Add a "Same players as last time" button that seats last session's children and characters in one tap.

   Lobby actions in C13 drop from 13 (rows 2-13) to about 3. Helps C13, P3, C1, P12. A last-session player list
   may **need backend support**.
6. **"Next session" means "same again".**
   - Session ended page: keep the summary and add one primary button, "Start Session 2 with Pip and Luna", which
     creates the session with the same settings and players and opens the lobby with codes showing.
   - Keep "Change settings" as a secondary link.
   - Default the name to the next number and offer seed ideas taken from the summary.

   P12 drops from 10 inputs + 1 scroll to about 2. Helps P12, P2, C10. Frontend if it reuses existing endpoints;
   carrying players **may need a backend endpoint**.
7. **Make End session deliberate.** Move it into the header ("End session…") with a confirmation that says what
   will happen ("The children's screens will go back to the code screen. The story so far will be saved."). Helps
   C13, P12, C10. Frontend only.
8. **Plain-language labels.** Drop the "p1:" and "p2:" seat ids. Rename Quick action to "Free action (doesn't use
   the turn)" and show it only during an encounter. Make the microphone button and status agree. Give the steering
   note its own heading. Rephrase the suggestions notice ("One idea couldn't be used. The others are here.") and
   show it in the Waiting list, not as a page banner. Fix the PIN message. Frontend only (Bug 6's partial-success
   wording is **backend**).
9. **Better picture states.**
   - While a picture is being made, show a chip "Picture of The Castle Gate · 6 s".
   - Caption arriving pictures with their subject.
   - Show "On the children's screens" as a small thumbnail in Now, and collapse the shelf to a thumbnail strip.

   Helps P8, C13, P5. Frontend, unless the subject title is not already in the parent view (then **wire change**).
10. **Keep drafts across a reload.** Save the half-typed composer and outcome text in sessionStorage. Helps P13.
    Frontend only.

**At a glance during play (Now strip):** scene, the picture on the children's screens, the buttons up and who has
picked, turn and round, waiting count, microphone on or off.
**One tap away:** use, edit or dismiss a suggestion, approve or reject a picture, Picture now, new buttons, Go with
this, Next turn, Back.
**Drawer or other page:** scene, activity, NPC and enemy editing; Story so far; Settings.
**Lobby:** shelf preparation, adventure seed, avatars, pairing.

## Keep

- The child screens: big buttons, a ✓ on the child's own pick, the "?" read-aloud buttons, and clear "Your turn" / "Grumble the Sock Goblin's turn" messages on both tablets.
- "For" switches to the current child automatically when an encounter turn starts. This is the best touch in the parent page.
- "Use as outcome" filling in the outcome in one tap.
- Approving a suggested set of choices puts it straight onto both screens in one tap.
- Suggestion cards show their kind and a countdown.
- Building the turn order by tapping names in order.
- Recovery after a closed tab: one PIN and the parent is back on Play with the scene, the buttons on screen and Child A's pick intact. The PIN form clears the field, says how many attempts are left, and accepts Enter. The children's tablets were unaffected.
- The Session ended page: short summary plus one obvious next button.
- Saved characters already exist and autocomplete. They only need to be visible and attached to the right seat.
- The approval gate held as far as I could see: pending pictures and suggestion cards never appeared on a child screen.
