# Walker D findings: pairing and the ask-pick-resolve loop (C1, C2, C3, C4, C5, C8)

Walked 2026-12-30 on the real built pages (demo server, ports 8456 and 8457, scratch data, canned
AI). Parent at 1366x800, children at 820x1180, one browser context per device, real clicks and
typing. Evidence: `docs/parent-redesign/evidence/walker-d/`. Invented names only (Child A plays
"Pip the Brave", Child B plays "Moss").

## Summary

1. The tools all work and they are fast. Buttons reach both child screens 0.13 to 0.14 s after the parent clicks. The child side is very good: big buttons, a check mark on the pick, a read-aloud "?" and the child can change their pick.
2. The loop is clunky because of where things are on the page, not because of what they do. On a fresh play page the "Action buttons" form and "Picks" start at y≈1060 at 1366x800, and AI suggestions keep pushing them lower (the page grows to 2,600 px). Every loop costs 2 scrolls, and up to 3 on a tablet, where the form is at y≈3,025.
3. There is no one-tap path. Yes/no means typing two words, and clearing the buttons means writing an outcome or using "Use as outcome" then "Resolve". "Quick action" is a checkbox with no visible effect.
4. Picks and buttons can be lost without warning. Approving an AI action set while buttons are up replaces them and drops the picks with no warning. Sending to one child silently takes the other child's buttons away. Nothing records what was resolved.
5. Pairing bug: the parent lobby does not update when a device pairs. It kept saying "No device yet" for 11 s (busy server) and 60 s (fresh run) until some unrelated event refreshed the page. Cause: `src/dnd/api/auth.py` `post_pair` publishes nothing.

## Per workflow

| Id | Result | Clicks | Fields | Scrolls | Waits | Top friction |
|---|---|---|---|---|---|---|
| C1 pair two devices, one wrong code | done with trouble | 2 ("Show code" x2) | 0 (children type) | 1 (pairing at y≈950 to 1,065) | 11 s, and 60 s on a fresh run, before the parent shows "paired" | Parent status does not update on pairing; the used code stays on screen; the parent cannot see what each device shows |
| C2 everyone, 3 choices, resolve | done | 3 (Show, Use as outcome, Resolve) | 4 (question + 3 choices; +1 if the outcome is typed) | 2 (to the form, then down to the picks) | 0 | The form and the picks are below the fold; the resolved outcome disappears and is shown nowhere |
| C3 Child B only, then Child A at the same time | done with trouble (second half impossible) | 3 ("For" dropdown x2, Show) | 3 | 1 | 0 | Only one set at a time: sending to Child A silently removed Child B's buttons; Child A's screen meanwhile is blank, with no "Moss is choosing" |
| C4 quick yes/no, up and down | done with trouble | 1 up + 2 down | 2 ("Yes", "No") | 1 (cold) | 0 | No yes/no preset; "Quick action" does nothing visible; there is no "take down" button |
| C5 replace a question after a pick | done | 1 | 4 | 0 to 1 | 0 | Child A's pick dropped silently; no confirmation, no record; the child screens swap instantly |
| C8 AI action set: send, picks, resolve | done | 3 (Approve, Use as outcome, Resolve) | 0 | 2 to 3 | 34.7 s from "Suggest now" to a new action set (canned), with no "thinking" feedback | No edit, no "for whom", no dismiss on the card; Approve silently replaces buttons already on screen |

### Loop timing (parent decides to ask, until buttons are on both child screens)

Machine time is what Playwright took, typing at 70 ms a character. The human estimate assumes about
1 s per field, button or scroll to find and hit, and about 3.5 characters a second while the parent
is also talking to two children. Latency is the time from the click to the buttons appearing on
both screens.

| Loop | Parent actions to buttons up | Machine | Human estimate | Latency | Then picks to cleared |
|---|---|---|---|---|---|
| C2 three choices, everyone | 1 scroll + 4 fields + 1 click (69 characters) | 6.2 s | ~26 s | 0.14 s | 1 scroll to see the picks + "Use as outcome" + "Resolve" (or type an outcome + "Resolve"): 0.11 s to clear |
| C3 two choices, Child B only | 1 scroll + 3 fields + 2 dropdown clicks + 1 click (44 characters) | 4.0 s | ~20 s | 0.13 s | "Use as outcome" + "Resolve" |
| C4 yes/no, no question | 2 fields + 1 click (5 characters), +1 scroll if starting cold | 0.6 s | ~5 to 6 s | 0.14 s | "Use as outcome" + "Resolve": 0.18 s |
| C5 replace (a pick is already in) | 4 fields + 1 click (47 characters) | 4.1 s | ~18 s | 0.14 s | same 2 clicks; the old pick is gone without a trace |
| C8 AI action set | 0 to 1 scroll + 1 click ("Approve ...") | n/a (1 click) | ~1 to 2 s once the card is seen | 0.13 s | 2 scrolls down to the picks + 2 clicks |

What each screen showed at each moment (parent viewport, Child A, Child B):
`C2-loop-strip.png`, `C5-replace-strip.png`, `C8-loop-strip.png`. In the strips, an empty
Child B frame means no picture was taken of that screen at that moment (it showed the same scene
title as Child A).

## Friction findings

1. **C1, high.** After Child A typed the right code, the child screen showed "Pip the Brave" at once, but the parent lobby kept showing "No device yet" and "(not paired)". It changed only when some other event refreshed the page: after 11 s in the busy run and after 60 s in a fresh run, both times when an AI suggestion arrived. Child B's card said "No device yet" while Child B's tablet was already showing "Moss". A parent cannot tell whether pairing worked without walking over to the device. `C1-02-B-paired-parent-still-not-paired.png`
2. **C1, medium.** "Pair devices" is the last section of the lobby, below the fold (y≈950 at 1366x800). Avatar previews and AI character offers push it and "Start" further down (Start at y≈1,745 once an avatar preview is up). The "Steering note / Suggest now" row sits between the player cards and the pairing codes. `C1-01-pair-section-below-fold.png`, `C1-03-lobby-long-with-offers.png`
3. **C1, medium.** Codes appear one seat at a time behind a "Show code" button. After a device has paired, its code stays on screen as "Code 4104 until 17:32" even though it is used and will no longer work. `C1-02-B-paired-parent-still-not-paired.png`
4. **C1, medium.** The parent cannot see what each child device shows. After "Approve avatar", the parent's player card goes back to "Reference picture … Make avatar" and no longer shows the approved avatar, which is now on Child A's tablet. The only pairing feedback is the word "(paired)". `C1-03-lobby-long-with-offers.png`
5. **C1, medium.** Developer-style seat labels "p1: Child A" and "p2: Child B" appear in the player cards and the pairing list.
6. **C1, low.** After pairing, the child screen is an avatar circle and a name on a blank page, with no "Wait for the grown-up" cue. The wrong-code message on the child ("That code did not work. Check the numbers, or ask for a new code.") is clear, and the field resets. The parent sees nothing about the failed attempt, which is fine.
7. **C1, low.** AI character offers ("Pip the Brave Mouse", 120 s countdown) appear inside a player card for a child who already has a character name. It is not clear whether "Approve" renames the character.
8. **C2, C3, C4, C5, C8, high.** On a fresh play page at 1366x800, "Action buttons" sits at y≈1,060 to 1,300 and "Picks" at y≈1,330 to 1,370. As suggestions pile up at the top (6 to 8 cards), the page grows to 2,534 to 2,619 px and the form moves further down. At 820x1180 (tablet) everything is one column, the page is 3,361 px tall and the Question field is at y≈3,025. The loop the parent repeats most is the one placed farthest from the top. `C2-00-play-page-full.png`, `T-play-tablet.png`
9. **C2, low.** The play page opens at the lobby's scroll position (scrollY 651, because Start was low on the lobby). The notices and suggestions at the top are off screen when play begins.
10. **C2, medium.** After "Show buttons" the form clears and the picks list appears under it, but the per-child pick lines are below the fold, so the parent scrolls again to see who picked. The picks are listed apart from the choices, with no tally next to each choice. `C2-loop-strip.png` (row 3)
11. **C2, medium.** The "What happens" outcome ("the troll dances and lets them pass") disappears after "Resolve". The children never see it, and the parent page has no round history ("Story so far" does not show it). The source shows it is written only to the event log (`state.py` `_action_resolved` just clears `action_set`). `C2-loop-strip.png` (row 4)
12. **C2, C4, medium.** There is no way to take buttons down without an outcome: "Resolve" stays disabled while "What happens" is empty, and there is no "Clear" or "Take down" button. The working path is "Use as outcome" (which fills the field with the choice label, e.g. "Bow") then "Resolve".
13. **C3, medium.** Only one set of buttons can be on screen. While Child B had buttons, sending "Pip, what do you do?" to Child A removed Child B's buttons without warning. The only notice is the button label "Show (replaces the buttons on screen)". The "For" dropdown resets to "Everyone" after each send. `C3-01-childA-blank-while-B-chooses.png`
14. **C3, low.** While the buttons are for Child B only, Child A sees just the scene title, with no "Moss is choosing" cue. `C3-01-childA-blank-while-B-chooses.png`
15. **C4, medium.** The "Quick action" checkbox has no visible effect: ticking it changed nothing on the parent page, and the children saw the same buttons. After two attempts I read the source: it matters only during an encounter, where resolving a quick set does not advance the turn (`src/dnd/api/play.py:232`). Outside an encounter it is noise, and the label does not explain it. `C4-01-quick-action-does-nothing.png`
16. **C4, medium.** There is no yes/no or other preset; the parent types "Yes" and "No". The Question field's grey placeholder "What do you do?" looks filled in, but an empty question is sent, so the children see two bare buttons with no question.
17. **C5, medium.** After Child A had picked "Right path", sending a new question dropped the pick with no confirmation and no record. Both child screens swapped instantly to the new question with no transition, so a child reaching for a button could tap the wrong one. `C5-replace-strip.png`
18. **C8, high.** Approving an AI action set while buttons are already up replaces them and drops the picks. In the test, Child A had picked "Cookie"; approving "The goblin has your sock! What now?" replaced the buttons and the pick vanished. The suggestion card gives no "replaces" warning, unlike the manual form.
19. **C8, medium.** Suggestion cards have only "Approve …": no "edit first", no "for whom", no "not now" or dismiss. An approved action set always goes to everyone exactly as written. Cards stay until they expire, still showing "0s left". `C8-00-suggestions-approve-only.png`
20. **C8, medium.** "Suggest now" gives no feedback (no "thinking…" text). The button sits under the growing list of suggestions, so it moves down the page as cards arrive. The first new action set came 34.7 s after the click (canned provider).
21. **C8, low.** Seven or eight suggestion cards of every kind (scene, NPC, enemy, activity, action set), each with its own countdown, form the biggest block on the play page. Action sets, the kind that feeds the loop, are mixed in with the rest.
22. **All, low.** Two identical notices, "Could not use the text provider's suggestions.", were stacked at the top while valid suggestions kept arriving. The wording is developer-style ("text provider") and does not say what to do. The source raises it whenever any card in a batch is invalid (`src/dnd/ai/suggester.py:194-197`).
23. **All, low.** The pages use unstyled default browser controls: 13 px buttons, inputs with no visual grouping, and "Show buttons" as small as "Use as outcome". A large "Pause microphone" button sits next to "Not listening" (the microphone is off in the demo, but the two still contradict each other).

## Bugs

1. **Pairing does not notify the parent.** `src/dnd/api/auth.py` `post_pair` (lines 324-377) issues the child token and returns without publishing anything to the hub. The parent re-reads its view only on WebSocket messages (`frontend/src/parent/App.tsx`, `ws.ts`), so `paired_seats` stays stale until an unrelated message (a suggestion arriving or expiring) comes in. With no other traffic it could stay stale indefinitely. Reproduce: fresh session, add two players, "Show code", pair a child device; the parent shows "No device yet" and "(not paired)" for 11 to 60 s. Fix: publish a `session.state` (or lobby) signal after a successful pair. **Backend.**
2. **Used pairing codes stay displayed.** After a seat pairs, its code and expiry ("Code 4104 until 17:32") stay in the "Pair devices" list. The code is single-use (`src/dnd/core/pairing.py` `redeem_code` marks it used), so a second device typing it fails. `frontend/src/parent/components/PairingCodes.tsx` keeps the issued code in local state. Low.
3. **Approving an action-set suggestion overwrites buttons on screen and their picks without warning.** Reproduce: show manual buttons, have Child A pick, then approve any "action set" suggestion card. The new set replaces the old, the pick is lost and nothing tells the parent. The manual form at least labels itself "replaces". Medium.
4. **The question placeholder is not a default.** `frontend/src/parent/components/ActionSetEditor.tsx:86` shows "What do you do?" as a placeholder, but `prompt: ""` is sent (line 53), so the children get buttons with no question. Low; either make it the real default or use a placeholder that does not look like content.
5. **Duplicate, misleading "could not use" notices.** `src/dnd/ai/suggester.py:196-197` posts a warning whenever part of a batch is invalid, even when the valid cards are shown. The notices stack (two identical banners). Low.
6. **The play page inherits the lobby scroll position.** After "Start", the page opens at scrollY 651, below the notices and suggestions. Low.

## Proposals (ranked)

1. **A pinned "Ask" bar, always on screen during play (helps C2, C3, C4, C5, C8).** Pin a compact panel on the right side or along the bottom of the play screen. It holds the question, choice inputs, "for whom" chips (Everyone / avatar A / avatar B) and "Send". In the same place, a live picks strip shows each child's avatar with their pick, and each choice carries a pick tally. Never scrolls. After: C2 = 4 fields + 1 click to send, 0 scrolls, picks visible without moving. The whole loop, including clearing, drops from about 11 actions with 2 scrolls to 6 or 7 with 0 scrolls. Frontend only.
2. **One-tap presets and repeat (C4, C2).** Chips: "Yes / No", "Go on / Wait", plus the last three sets used ("Again"). One tap puts them up. After: C4 = 1 tap up, 1 tap down (from 3 actions plus typing, 1 scroll and 2 clicks down). Frontend only; recent sets can live in the page's own state.
3. **"Done" clears the buttons; the outcome is optional (C2, C3, C4, C5, C8).** One "Done" button takes the buttons down. Tapping a choice in the picks strip marks it as what happened, and a free-text outcome becomes optional. After: clearing = 1 tap (from 2, or a typed field). Frontend if the backend accepts an empty outcome; **may need a backend change** to `decide_resolve` and the resolve body validation.
4. **AI action-set cards get three actions: "Send", "Edit first", "Not now" (C8).** "Edit first" loads the set into the Ask bar, where the parent can change words or "for whom" and then send it. That is still a parent approval, because the parent presses Send. "Not now" dismisses the card. Show action sets in their own small row next to the Ask bar, not mixed with scenes and NPCs. After: C8 = 1 tap to send (unchanged) or 2 taps to edit and send; resolving = 1 tap (Done); 0 scrolls. "Edit first" is frontend only; "Not now" **needs a backend dismiss route** if none exists.
5. **Protect picks when replacing (C5, C8, C3).** When a pick exists, Send (and an AI card's Send) reads "Replace — Child A picked Right path". Replaced sets are kept in the round history (proposal 6). Frontend only for the warning.
6. **A round history line (C2, C5, C8 and the story).** A compact log near the top: "What do you do? → A: Cross the bridge, B: Sing to the troll → the troll dances". Today the outcome vanishes. **Wire change:** the parent view must expose resolved and replaced sets, which are now only in `events.jsonl`.
7. **Pairing that updates itself and shows what each device shows (C1).** Publish a signal on pair (**backend**, bug 1). On entering the lobby, show every seat's code inside its player card, with no "Show code" click. Hide a code once used and replace it with "Child A's tablet: Pip the Brave" plus a thumbnail of the device's avatar. Put the pairing area at the top of the lobby, the first thing to do, with Start next to it. After: C1 = 0 clicks, 0 scrolls, 0 waits for the parent. Mostly frontend; the push is backend.
8. **A "waiting" cue on the other child's screen (C3, C7).** When buttons are for Moss only, Pip's screen shows Moss's avatar and "Moss is choosing". Keep it calm and friendly. **Wire change:** the child view must carry "buttons are for seat X" without the other child's choices.
9. **Per-child sets at the same time (C3, second half).** Allow one set per seat. **Backend and wire change:** `state.action_set` is a single slot today. This is lower priority than 1 to 8; proposal 8 covers most of the need.
10. **Plain labels.** Replace "p1:" with the avatar plus "Child A · Pip the Brave". Remove "Quick action" outside encounters; inside one, name it "Doesn't use the turn". Rewrite the notice as "Some ideas couldn't be used; the rest are below" and merge duplicates. Use a real default question ("What do you do?") or a placeholder that does not look like content. Frontend only, except merging notices, which can happen in the frontend.
11. **The suggestion tray stays one tap away.** Show a count badge ("4 ideas") with the newest first. Pin "Suggest now" at the tray's top with a "thinking…" state, and remove cards at 0 s. Frontend only.

What must be visible at a glance during play: the scene and picture the children see, the buttons on screen with who has picked, any action-set ideas waiting, whose turn it is, and the microphone state. One tap away: the full suggestion tray, the cast lists, picture tools, the encounter setup. Lobby or another page: the shelf-picture prep, avatar making, pairing.

## Keep

- The child buttons: large, colored, readable, a check mark plus a gold ring on the pick, the read-aloud "?" beside each choice, and the child can change their pick (Left then Right worked).
- Instant delivery: 0.13 to 0.14 s from the parent's click to both child screens, and 0.11 to 0.18 s to clear.
- The approval gate held: no AI card reached a child screen before the parent pressed Approve, and the children saw only approved buttons.
- "Use as outcome": a good one-tap idea. Promote it to "tap the choice that happened".
- The "For" selector, and the honest "Show (replaces the buttons on screen)" label on the manual form.
- One-click send of an AI action set: the fastest loop on the page (one click to buttons up). Keep it and add "Edit first" beside it.
- The child pairing screen: one big field, a big "Go" and a friendly wrong-code message; the child shows the right character name and the approved avatar arrives live.
