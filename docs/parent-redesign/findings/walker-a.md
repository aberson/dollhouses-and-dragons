# Walker A findings: setup, lobby, avatars, prepared pictures, shared screen

Walker `walker-a`, 2026-12-30. Workflows P1, P2, P3, P4, P5, P14 (parent app; the one shared tablet
was paired in P14 to reach play). I used demo servers on ports 8441 and 8442 with scratch data under
`<scratch>/walker-a\`, and drove them with Playwright (parent at
1366x800, tablet look at 820x1180). I chose every next action from the screenshots and page text.
The source was read only after getting stuck (P2) and to explain bugs. History for P2 and P3: I
played Session 1 of "Moonberry Woods" (Child A = Sir Pip, Child B = Lark, a scene, an NPC, three
transcript lines), then ended it.

Screenshots: `docs/parent-redesign/evidence/walker-a/`.

## Summary

1. All six workflows can be finished, but five of them had trouble. The tools work. What a parent needs to know is hidden, and the next step is not obvious.
2. **The most important finding:** a week later the parent cannot find out what happened last time. The story summary appears once, on the "Session ended" page, and nowhere after that. The backend already serves it (`GET /api/campaigns/{cid}`), but no parent page asks for it.
3. Characters do not really carry over between sessions. A saved character's approved avatar is not attached in the next session. Fixing a typo in a name makes a new character and drops the avatar.
4. The lobby and play pages move under the parent's hand: full-size pictures, a page that scrolls by itself, cards that collapse, warning banners that pile up, and a "(not paired)" line that never updates.
5. Fixes that need little work: open on a "last time" campaign card with a one-tap "same players again" button; one row per child in the lobby; thumbnails instead of full-size pictures; a "making… 6 s" state where the job runs; a real rename; and plain words instead of developer labels.

## Per workflow

Counts are parent actions at 1366x800. A click on a field before typing counts as a click. A
scroll counts each time the target was outside the window.

| Id | Result | Clicks | Fields | Scrolls | Waits | Top friction |
|---|---|---|---|---|---|---|
| P1 | done | 10 | 5 | 1 | about 1 s per step | Long single form; "Create session" below the fold; developer labels ("whisper", "Seconds between pictures"); "Who lives there" and "Main creature" overlap |
| P2 | done with trouble (stuck on "what happened last time") | 6 (3 of them hunting) | 2 | 1 | 2 s | No "last time" anywhere; session name defaults to "Session 1" again; seed and players not carried over |
| P3 | done with trouble | 7 | 3 | 1 | about 18 s for Child B's name card | Saved characters hidden in a dropdown arrow that only shows on focus; the first AI name card went to Child A (already named); cards repeat and expire after 2 min |
| P4 | done with trouble (typo fix loses the avatar) | 5 | 1 | 3 | 9 s + 8 s (pictures) | No "making…" state; Approve and Redo sit far apart under a 390x260 picture; no "approved" mark; rename means retyping into an empty field, which makes a new character |
| P5 | done with trouble | 7 | 1 (3 lines) | 3 | 10 s for 2 pictures, 14 s for the 3rd | Lobby shelf pushes the page 700 px down; approved pictures then vanish from the lobby; in play, a big bulleted list with no "showing now" mark on the shelf |
| P14 | done with trouble | 11 (+1 on tablet) | 5 (+1 on tablet) | 2 | 1 to 2 s | Session name to fix again; lobby never shows the tablet as paired; no child-page address shown; play page shows no device status |

## Friction findings

1. **P2, high.** After sign-in, the parent lands on "New session". There is no story so far, no list of past sessions and no characters. I tried the campaign name, which is a radio button that does nothing, and Settings, which shows pacing and models. Then I was stuck. The summary is only on the Ended page (`frontend/src/parent/pages/Ended.tsx:29`), which is gone once "Set up the next session" is pressed. `P2-02-after-signin.png`
2. **P2 and P14, medium.** Each new session starts from a blank form. The name says "Session 1" even with 1, 2 or 3 sessions already in the campaign. The seed, the player count and the screen mode are not taken from last time. In Session 2's play page the seed card says "No seed for this session". `P2-02-after-signin.png`
3. **P1, medium.** Setup is one long form with every option at the same weight. "Create session" sits at y=896, below the 800 px window. The labels are written for a developer: "Listen to the room with whisper", and "Seconds between pictures" (pictures of what? automatic ones?). "Who lives there" and "Main creature" overlap, so I had to guess where "a friendly dragon" goes. "Settings" is a lone button above the form, and opening it pushes the form down by 380 px. `P1-02-after-pin.png`
4. **P1 to P5, medium.** The top-left corner of every lobby and play page shows "Live transcript", a large "Pause microphone" button and "Not listening" together. The button says the microphone is on while the text says it is off. The panel takes the most valuable corner of the screen. (The harness turns audio off, so the mismatch may come from the harness. Even so, the screen should not offer to pause a microphone that is not listening.) `P1-05-lobby.png`
5. **P3, high.** Saved characters are hard to find. When adding a player, the only clue is a native dropdown arrow that appears only after clicking into "Character name". Once a player is added, each card shows "Saved characters: Lark, Luna Sparklehoof" buttons, but nothing says that tapping one swaps the character, and no avatars are shown. The labels "Child A" and "Child B" have to be typed again every week. `P3-02` (not kept), `P4-08-renamed.png`
6. **P3, medium.** No AI name was offered when Child B was added. After "Suggest now", the first character card landed in Child A's card, though Child A already plays Sir Pip. Child B's card came 15 s later. Cards show "character | 116s left" and then vanish. They come back every minute as duplicates (two "Pip the Brave Mouse" cards, then two "Luna Sparklehoof" cards, even after Luna had been chosen). There is only an Approve button: no "not this one", and no way to give a card to the other child. `P3-03-after-suggest-now.png`
7. **All lobby and play pages, high.** Full-width warning banners ("Could not use the text provider's suggestions.") appear about once a minute and stack (four by Session 3). They use developer words and push the page down by 40 px each. They also survive the end of the session: they were still on the Setup page and in the next lobby. In this harness they come from canned rows for seats p3 and p4. The real trigger is any single bad row in a batch, even when the good rows were used (`src/dnd/ai/suggester.py:196-197`). `P4-08-renamed.png`
8. **P3 to P5, medium.** The page scrolls by itself. The lobby jumped to y=406 when suggestions arrived. The play page opened at y=375 in Session 1 and at y=1118 in Session 2, not at the top. The parent loses their place and has to hunt again.
9. **P4, medium.** Avatar feedback is thin.
   - After "Make avatar", the only sign is a greyed-out button: no "making…" text and no timer.
   - The picture arrives at 390x260 px. "Approve avatar" sits at its bottom-right corner and "Redo avatar" on the next line at the left, so the two choices are far apart and below the fold.
   - After Redo, the picture disappears and the card shrinks by about 300 px, so everything below jumps.
   - After approval nothing says "approved": the same picture shows with a "Make avatar" button wrapped awkwardly beside it.

   `P4-04-avatar-buttons.png`
10. **P4, high.** Fixing a typo is not an edit. The "Character name" field in the card starts empty, so the whole name has to be retyped. Pressing Set makes a new character: the approved avatar is gone, and the misspelled "Luna Sparklehoof" stays in the saved list for every later session (see Bugs 1 and 2). `P4-08-renamed.png`
11. **P5, medium.** In the lobby, the shelf pictures arrive full size (about 365x245 each) between the shelf box and the players, which pushes the players and Start about 700 px down. Once approved they disappear from the lobby, with no "3 pictures ready" line, so the parent cannot see that the work was done until play starts. "Pictures queued." stays on screen after all three arrive. "Shelf" is a builder's word. `P5-02-shelf-ready.png`
12. **P5, medium.** The play page shows the shelf as a bulleted list of three full-size pictures. At 1366 wide each "Show …" button sits under its picture and right above the next one, so it is unclear which picture a button belongs to. After "Show A glowing cave", the shelf item gets no mark. The confirmation ("On the children's screens now") appears in a different card further down. The "Prepare shelf pictures" heading and box overlap the top edge of the Pictures card. `P5-06-cave-shown.png`
13. **P14, medium.** The pair row says "On each shared screen, open the child page and type the code", but there is one shared screen and no address for the child page. The parent has to know `http://<computer>:<port>/child`. After the tablet paired, the parent lobby still showed "Shared screen (not paired)" with the code on screen (checked 3 s later, before pressing Start; see Bug 4). The play page shows nothing about whether the tablet is connected. `P14-04-shared-code.png`
14. **All, low.** Seat ids appear as labels: "p1: Child A", "p2: Child B", in the player cards and the pair rows. `P1-05-lobby.png`
15. **Seen while making the P2 history, medium.** "End session" is a small button at the far bottom-left of the play page. It ends play at once, with no confirmation, and cannot be undone.
16. **Tablet look (820x1180), medium.** No page overflows sideways, which is good. Setup and lobby fit in 1 to 1.1 screens. The play page is one column 3095 px tall (2.6 screens): the shelf's three pictures take about 700 px, "On the children's screens now" sits 1,800 px down, the microphone is at the very top and End session at the very bottom. `T-01-play-tablet.png`

## Bugs

1. **A saved avatar never comes back in a new session (backend).**
   - Repro: in Session 2, approve an avatar for "Luna Sparklehoof". In Session 4, add Child B as "Luna Sparklehoof".
   - Result: `GET /api/sessions/current` shows `state.players[1].avatar_image_id = null`, and the lobby offers only "Make avatar". Meanwhile `saved_characters` lists that character with an `avatar_url`.
   - Cause: a player starts with `avatar_image_id: None` (`src/dnd/game/state.py:134`). The child view builds `avatar_url` only from this session's `avatar_approved` events (`src/dnd/game/views.py:87-95`), so the campaign-level avatar file is never used. The parent page never shows saved avatars either.
2. **Renaming a character makes a new one and drops the avatar (backend).**
   - Repro: in the lobby, Child B plays "Luna Sparklehoof" with an approved avatar. Type "Luna Sparklehooves" in the card's Character name and press Set.
   - Result: the avatar is gone, the new id is `luna-sparklehooves`, and the old misspelled character stays saved.
   - Cause: `resolve_character` derives the id from the name's slug (`src/dnd/api/players.py:103-125`), and `_character_set` clears the avatar when the id changes (`src/dnd/game/state.py:143-145`).
3. **The default session name is always "Session 1" (frontend).** It comes from `DEFAULT_FORM.name` (`frontend/src/parent/pages/Setup.tsx:40`), whatever the campaign's session count.
4. **Pairing does not notify the parent page (backend).** `post_pair` (`src/dnd/api/auth.py:324-377`) issues the child token but publishes no topic, so the lobby keeps "(not paired)" and the code until some other event makes it fetch again. Repro: P14. Pair the tablet with the code shown, then look at the lobby. I did not check whether it updates later on an unrelated event. This affects per-child pairing too ("No device yet").
5. **Warning banners pile up and outlive the session (frontend, plus suggester behaviour).**
   - Each batch with any invalid row publishes a new notice (`src/dnd/ai/suggester.py:164-173`, `:196-200`). The parent shows each notice as its own banner, keeps it after the session ends, and still shows it on Setup and in the next lobby.
   - The harness caused these with rows for seats p3 and p4, but a real model can do the same.
6. **Lobby name suggestions target seats that already have a character, and repeat (backend prompt and filter).** The prompt asks for "a seat (an existing player)" but does not exclude named seats (`src/dnd/ai/prompts.py:171-174`). `parse_batch` does not filter them either (`src/dnd/ai/suggester.py:93`). The harness makes this worse by suggesting for every seat.
7. **Layout overlap, low (frontend).** On the play page, the "Prepare shelf pictures" heading and its box overlap the top border of the Pictures card (Session 1 play screenshot; visible in `P5-06-cave-shown.png`).

## Proposals

Ranked by benefit for the effort. Each notes the workflows it helps and the action count afterwards.

1. **A "Last time" campaign card before the form (frontend only; the data is in `GET /api/campaigns/{cid}`).**
   - After sign-in, show each campaign as a card with the story so far, the date and name of the last session, and the saved characters with their avatars.
   - Add one big button: "Start Session 3 with Child A and Child B". It creates the session with the next name and last time's options and seed, then pre-adds the same children with the same characters. That is a few POSTs from the frontend; a small backend "repeat last session" endpoint would be tidier but is optional.
   - "New campaign" and "Change options" stay one tap away.
   - Helps P2 and P3, and P14 when the mode is reused. P2 goes from 6 clicks plus a failed hunt to the PIN plus 1 click. P3 for Child A goes from 3 clicks and 2 fields to 0.
2. **A real rename and avatars that carry over (backend: event or field change).**
   - Editing the name keeps `character_id` and the avatar.
   - Choosing a saved character attaches its saved avatar in the new session (still parent-approved, since it was approved once).
   - The Character name field starts filled with the current name.
   - Helps P3, P4 and C12. Fixing the typo in P4 goes from a retype that loses the avatar to 1 click, a small edit and Enter.
3. **The lobby as one row per child (frontend).**
   - Each row holds the child label; a character picker listing saved characters with avatar thumbnails; the current name, editable in place; a fixed 96 px avatar slot with Make, Redo and Approve beside it; and the device status with its code.
   - AI name ideas appear as chips in that child's row, only for rows without a character, with no countdown in the lobby. Tap a chip to use it; an "x" drops it.
   - Helps P3, P4 and P14. P3 goes from 7 clicks and 3 fields to about 3 clicks and 1 field. P4 goes from 5 clicks and 3 scrolls to 4 clicks and 0 scrolls.
4. **Show work in progress where it happens (frontend).**
   - A running job shows "Making avatar… 6 s" (later "Making picture… 12 s") in its fixed slot.
   - Approved items get a clear "Approved" tick.
   - Nothing changes size when a job starts, finishes or is redone.
   - Turn off the automatic scrolling: the page stays where the parent left it.
   - Helps P4, P5, P8 and P15. Removes about 2 scrolls per avatar.
5. **Ready pictures as a thumbnail strip (frontend).**
   - In the lobby: the titles box, then 120 px thumbnails, each with a tick and a cross, and a counter that stays ("3 ready").
   - In play: the same strip, with a ring and a "showing" label on the picture the children see. Tapping a thumbnail shows it, with "Undo" for a few seconds.
   - Rename "shelf" to "Ready pictures".
   - Helps P5 and P8. P5 goes from 7 clicks and 3 scrolls to 6 clicks and 0 scrolls.
6. **A thin status bar at the top of lobby and play (frontend, plus one backend publish).**
   - It shows the microphone (on or off, with a level dot), devices or the shared screen (connected or not, updated live; this needs `post_pair` to publish a parent topic, a backend change), what is waiting (suggestions, pictures), and the picture the children see.
   - It replaces the transcript corner, which can collapse to a drawer.
   - Helps P14, P10, P15 and C1. "Is the tablet connected?" goes from not knowable to a glance.
7. **One plain status line for helper problems instead of stacked banners (frontend; the wording could change in the backend).**
   - De-duplicate repeats, say "The story helper sent one idea it could not use", and clear the line when the session changes.
   - Helps every workflow and removes up to 4 stacked banners.
8. **A shorter setup form (frontend).**
   - Keep: campaign; "Screens: one per child / one shared"; and the seed.
   - Move to "More options" or Settings: microphone (relabel "Listen to the room (microphone)"), and "Seconds between pictures" (relabel "Automatic picture every … s").
   - The number of players comes from the players added in the lobby.
   - Merge "Who lives there" and "Main creature", or give them examples.
   - The Create button stays visible.
   - Helps P1, P2 and P14. P1 goes from 10 clicks and 1 scroll to about 8 clicks and 0 scrolls.
9. **Pairing help on the screen (frontend; a backend change if the LAN address must be computed).** Show the child-page address and a QR code next to the code. For one shared screen, say "Open this on the tablet". Helps P14 and C1.
10. **Remove developer labels (frontend).** "p1:" becomes the child's label; "whisper" becomes "microphone"; "text provider" becomes "story helper"; "shelf" becomes "ready pictures". Helps every workflow.
11. **Safer End session (frontend).** Move it to the header with the session name and confirm in one line: "End Session 2? The children's screens will clear and the story will be saved." Helps P12 and C10.
12. **Tablet layout (frontend).** At 820 px, keep the status bar at the top. Show thumbnails, not full pictures. Fold Encounter and Action buttons into tabs or accordions so play fits in about 1.3 screens instead of 2.6. Helps every workflow on a tablet.

At a glance during play: the status bar (microphone, devices, waiting count, what the children see). One tap away: the ready-pictures strip, action buttons, encounter. In the lobby or on the campaign card: characters, avatars, pregenerating pictures, pairing, options. In Settings only: pacing and models.

## Keep

- **PIN setup.** Clear inline errors ("The two PINs do not match.", "Use 4 to 12 digits."), a numeric keypad, and Enter works.
- **Campaign creation.** Creating a campaign selects it automatically, and Enter creates it.
- **The lobby summary line.** "2 players, one shared screen, whisper on. Seed: a castle, gentle, a friendly dragon" is a good one-line check; keep it, in plain words.
- **Saved characters.** Typing a saved name reuses it (case-insensitive slug), and the idea of one-tap saved-character buttons is right. They only need to be visible and show avatars.
- **Character suggestion cards.** One-tap "Approve Luna Sparklehoof" sets the name at once.
- **Avatar requests.** No reference picture is needed. "Redo avatar" is one tap and merges reject with ask again.
- **The pairing code.** It is big, with an expiry ("Code 2431 until 17:38") and a "New code" button. The child pairing page reads well ("The code is on the grown-up's screen").
- **Shared-screen mode.** It needs just one code, and the child screen shows both characters.
- **Picture tools.** Preparing pictures before play, one-tap "Show" in play, and the "On the children's screens now" preview. The tools themselves are good.
- **The Ended page.** Its "Story so far" is exactly the content P2 needs; it only needs to live on the campaign card too.
