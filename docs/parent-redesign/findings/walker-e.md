# Walker E findings: child devices during play (C6, C7, C9, C10, C11, C12)

Walked 2026-12-30 on the real pages: demo servers on ports 8461 and 8462 (the second with
`--text-delay 20`), scratch data under the job's `tmp\walker-e\`, Playwright with Chrome, parent at
1366x800, child devices at 820x1180. To simulate a dropped Wi-Fi link I put a small TCP proxy on
port 8463 in front of one child device. The proxy could stop forwarding without closing either side
(the server's close frame is lost), then drop the server side and leave the device's socket open
and silent. Invented names only: Child A plays "Pip the Brave" (later "Pip the Bold"), Child B plays
"Moss". Screenshots are in `docs/parent-redesign/evidence/walker-e/`.

## Summary

1. **C10 reproduced, cause found.** Old action buttons stay on a child device if that device misses the end-of-session push (a Wi-Fi drop, a sleeping tablet, a dead socket). They stayed through the next session's lobby and its Start, until the child tapped one; that tap threw the device back to "Type the code". The child page has no liveness check and never re-reads its view by itself (Bug 1).
2. **A second way buttons linger:** End runs the AI summary *before* the session is marked ended. For that whole wait (up to the 60 s text timeout with the real tool) the buttons stay live on every device, and a tap hangs on "..." (Bug 2).
3. When every device is connected, End works well: the devices go to "Type the code" within about 2 s. But every new session means pairing every device again, and the pairing status in the lobby does not update until the parent reloads the page (Bug 3).
4. The Play page has no pairing codes, no rename and no avatar controls, so C9 (rejoin mid-play) and C12 (rename or new avatar mid-play) cannot be done by hand. The backend allows both, and child devices follow at once when they are done through the API.
5. Approvals reach the children instantly and nothing unapproved leaked (C6). Turns show clearly as text (C7). But a new scene leaves the old picture on the child screen, and "Your turn" is plain text that a pre-reader cannot read.

## Per workflow

| Id | Result | Clicks | Fields | Scrolls | Waits | Top friction |
|---|---|---|---|---|---|---|
| C6 | done with trouble | 5 (Set scene, Approve suggestion, Picture now, Approve, Reject) | 2 | 3 | 1 (about 8 s picture) | After a new scene the children still see the old scene's picture, and the new title is hidden (it becomes only the picture's alt text). Pending pictures have no caption saying what they are for. |
| C7 | done | 12 (enemy add 1, 3 participants, Start, 3 x Next, Show, Use as outcome, Resolve, End encounter) | 4 | 2 | 0 | "Your turn" is the same black text as everything else, with no colour, no avatar and nothing read aloud: Child B (pre-reader) cannot tell. Resolve stays disabled until "What happens" is filled, and nothing says why. |
| C9 | could not do it (mid-play rejoin); done with trouble (wrong child, in the lobby) | mid-play: no path; lobby fix: 1 (Show code) plus closing the child's tab | 0 | 1 | 0 | Closing a child tab loses its pairing (the token is kept in sessionStorage). The Play page has no codes. A wrongly paired device keeps its seat, and the parent sees only "Device paired". |
| C10 | done with trouble (bug reproduced) | 8 per round (End, Set up the next session, Create session, 2 x Add player, 2 x Show code, Start) | 5 (session name retyped, 2 x child label, 2 x character) | 2 | 1 to 2 s with the demo summary; up to 60 s with the real tool | Every device must be paired again each session. A device that missed the end shows yesterday's buttons into the next session. |
| C11 | done with trouble | 3 (Show buttons, Resolve path) | 3 | 1 | 0 | The shared screen makes one pick for the whole party ("Shared screen: Climb the tree"). A set aimed at "Child B only" shows on the shared screen with no sign of whose it is. |
| C12 | could not do it by hand | none possible on Play (Settings checked, child names are not clickable) | 0 | 2 (hunting) | 0 | Rename and avatar exist only in the Lobby. Done through the API, the child device followed the rename and the avatar within 1 s. On Play, the pending avatar has the same "Approve (show the children)" button as a scene picture. |

## Friction findings

1. **C10, high.** After End, a child device whose link dropped keeps showing the last buttons ("What do you do?") indefinitely. Watched for 90 s after End, then through the next session's lobby and its Start. The parent cannot see this: in the new lobby the seat reads "not paired", so the parent assumes that tablet is blank. `C10-03-dropped-link-after-end.png`, `C10-04-old-buttons-next-lobby.png`, `C10-05-old-buttons-next-session-started.png` (pixel-identical to `C10-01-buttons-up.png`).
2. **C10, high.** When the child finally taps one of those old buttons, the screen jumps to "Type the code", with no explanation and the tap lost. To a pre-reader this looks like the game broke. `C10-06-after-tapping-old-button.png`.
3. **C10, medium.** While End runs (the parent sees only the small text "Ending session..." at the very bottom of the page), the children keep live buttons. A tap shows "..." for the whole wait: 19 s in my run with a 20 s summary delay, up to 60 s with the real tool. Then the device drops to pairing. `C10-07-shared-buttons-while-ending.png`.
4. **C10, medium.** Each new session needs every device paired again: Show code twice and type two codes, even with the same children on the same tablets a minute later.
5. **C10 / C1, medium.** Lobby pairing status does not update when a device pairs. The seat still said "No device yet / (not paired)" with both devices showing their characters. Only a page reload showed "Device paired".
6. **C10, low.** "Set up the next session" opens the full Setup form with the session name defaulting to "Session 1" again (the third session was also "Session 1"). Players are not carried over. The saved-character list does help, through the browser's autocomplete only, and it is invisible until you type.
7. **C10 (server stopped), medium.** If the host stops (the laptop shuts) with buttons up, the child screens look completely live: buttons are up, nothing is dimmed, there is no "waiting". A tap shows a red "retry?" that stayed for 40 s after the server came back. `C10-11` (not kept; reproduced in the run log).
8. **C6, medium.** A new scene does not change or clear the main picture. The children kept seeing the Pillow Fort picture after the parent set "The Glow-worm Cave"; the new title appears nowhere on the child screen (it is only the picture's alt text). The parent's Scene card still says "(the children see the title)", which is false once any picture is up. `C6-01-new-scene-old-picture.png`.
9. **C6, medium.** Pending pictures have no caption: no scene, no "avatar for Pip", no age. The first one was made by the 60 s timer before any scene existed and went to the shelf as "Scene picture" (the known issue #17). With suggestions open, the Pictures panel sat at y 1300 to 1700, two scrolls down.
10. **C6, low (kept).** Approvals reached child screens in about 0.3 s. Unapproved suggestions and the rejected picture never reached the child view (checked in both the DOM and `/api/child/view`).
11. **C7, medium.** The turn banner is text only. For Child B (pre-reader) "Pip the Brave's turn" and "Your turn" look the same. It is not read aloud, and the screen does not change colour or show whose avatar. `C7-01-not-my-turn.png`.
12. **C7, low.** Resolve is disabled until "What happens" has text, and nothing says so. A parent must find "Use as outcome" first: 2 clicks to clear one set.
13. **C7, low (kept).** "For" defaults to the child whose turn it is, and Resolve advances the turn by itself. Both are good.
14. **C9, high.** A child who closes the browser tab mid-play is out until the next session: the token lives in sessionStorage, and the Play page has no pairing codes (`PairingCodes` is rendered only in `frontend/src/parent/pages/Lobby.tsx:158`). The backend issues a code mid-play without complaint: I re-paired through `POST /api/auth/pairing-codes`. `C9-01-reopened-tab-no-code-on-play.png`.
15. **C9, medium.** Pairing a second device with Child A's code leaves both devices as Pip; the first is not revoked. The parent sees "Device paired" for both seats either way. The only fix is to close the tab on the wrong device (the child page has no "this is not me" button) and pair it again with Child B's code.
16. **C11, medium.** A shared screen records one pick for the whole party. A set aimed at "Child B only" shows on the shared screen with no highlight of Moss, so the children cannot tell whose question it is unless the parent wrote the name into the question. `C11-01-shared-screen-set-for-one-child.png`. The lobby text "On each shared screen, open the child page" reads oddly for a single tablet.
17. **C12, high.** The Play page has no rename or avatar controls. The child names on Play ("Child A (Pip the Brave)") are plain list items. Settings has only pacing and models.
18. **C12, medium.** A pending avatar requested mid-session (through the API) appeared in the Play page's Pictures panel. Its button reads "Approve (show the children)", the same as a scene picture; only the second button ("Redo avatar" versus "Reject (delete)") hints which is which. A parent could easily put an avatar up as the scene. `C12-01-avatar-pending-unlabelled.png`.
19. **Tablet look (820x1180).** Play is one long column, 3,110 px tall. Action buttons and End session are about three screens down, and the suggestion cards have uneven widths. Signing in after an End lands on Setup, so the story text is shown only on the page right after End.

## Bugs

### Bug 1 (high): action buttons linger between sessions on a device that missed the end (C10)

**Reproduction (real pages, per-child mode):**
1. Start a session with two paired devices and put up buttons for everyone.
2. Make Child A's link drop: the proxy stops forwarding, as when Wi-Fi drops or a tablet sleeps.
3. End the session. Child B (connected) goes to "Type the code" within 2 s. Child A keeps the buttons.
4. Restore the network with the device's old socket dead but not closed: the server side is gone, the device's side stays open and silent.
5. Child A shows the buttons for 90 s and more (I watched 90 s), through "Set up the next session", the new lobby, pairing Child B and Start of the new session.
6. Tap an old button: the pick is refused with 401 and the device jumps to the pairing screen.

Variants:

| Variant | What the child device showed | Buttons linger? |
|---|---|---|
| Tab left open, connected, buttons unresolved | Pairing screen within about 2 s of End; pairing again needed for the next session | No |
| Tab reloaded mid-play | Stays paired (sessionStorage survives a reload) | n/a |
| Tab reloaded or reopened after End | Pairing screen | No |
| Buttons resolved before End | Nothing to linger | No |
| Shared screen, connected | Same as per-child; pairing screen at End | No (except during the summary wait, Bug 2) |
| Link dropped during End (Wi-Fi drop, sleeping tablet) | Old buttons stay indefinitely, into the next session | **Yes** |
| Server stopped with buttons up (no End) | Buttons look live; a tap shows "retry?"; they come back after restart (the session is still open) | Yes, until End |
| During End with a slow summary | Buttons live for the whole summary wait | Yes, up to 60 s (Bug 2) |

**Cause.** The child screen learns that its session ended in exactly two ways: a WebSocket close with code 1008 pushed by the server, or a 401 on one of its own requests. If the push is lost, nothing on the device ever asks again.

- `frontend/src/shared/wsClient.ts:226-233`: the client answers the server's `ping` with `pong`, but it keeps no timer of its own. When pings stop arriving (the server has dropped the connection, as `src/dnd/ws/server.py:440` does after `WS_PING_TIMEOUT_DEFAULT_S`, `src/dnd/config.py:116`), the client never notices. The socket stays "open" from the page's point of view. A reconnect happens only in `handleClose` (`wsClient.ts:249-271`), and on a dead link with no traffic from the client that is never called.
- `frontend/src/child/App.tsx:92-112` and `:114-126`: the view is fetched only when `reloads` changes: on a `session.state` signal, on socket `ready`, or after a pick. There is no re-read when the page becomes visible again (a tablet waking), when the network comes back (`online`), or on `pageshow`. The last `view` (with its `action_set`) is never cleared while the link is silent, so `App.tsx:172-178` keeps rendering the old buttons.
- The backend is correct here: the child tokens are revoked before `session_ended` is appended (`src/dnd/game/engine.py:421-426`), any request from the old token is refused (`src/dnd/api/auth_dep.py:101-104`), and a reconnect is closed with 1008 (`src/dnd/ws/server.py:568-572`). That is why the first tap fixes it: the device has to *send* something before it can learn anything.
- Contributing, defence in depth: `src/dnd/game/state.py:118-121` (`_session_ended`) clears `encounter` but not `action_set`, so the folded state of an ended session still says buttons are up. A child token cannot reach that state today, but nothing in the state itself guarantees it.

**Smallest correct fix (frontend only, no wire change). Not applied.**
1. `frontend/src/shared/wsClient.ts`: add a silence watchdog. Arm it on `ready`, reset it on every message (pings come every 20 s, `config.py:115`). If nothing has arrived for about 45 s (a `silenceTimeoutMs` option, default 45_000), call `this.dropSocket()` then `this.handleClose(undefined)`. The normal reconnect then follows; the server answers a revoked token with 1008, and the existing path runs `clearToken` and `onAuthRefused`, which takes the device to the pairing screen. Clear the timer in `stop()` and `dropSocket()`.
2. `frontend/src/child/App.tsx` (`ChildScreen`): add an effect that calls `reload()` on `document` `visibilitychange` (when `visibilityState === "visible"`) and on `window` `online` and `pageshow`. A woken tablet then re-reads `/api/child/view` at once: a 401 from an ended session clears the token through `onUnauthorized` and shows pairing, without waiting for the socket.
3. Defence in depth (backend, one line): in `state.py:118-121` also set `state.action_set = None`, so an ended session's state never claims buttons are up.

**Tests that would catch it:**
- vitest, `frontend/src/shared/wsClient.test.ts`: "closes a silent socket and reconnects". Use the fake socket and fake timers: deliver `ready`, advance 45 s with no messages, and expect the first socket closed and a second socket created. Then close the second with 1008 and expect `clearToken` and `onAuthRefused` called once each. Red today: no second socket is ever made.
- vitest, `frontend/src/child/App.test.tsx`: "re-reads the view when the page becomes visible and shows pairing after the session ended". Use a fake API that returns a view with an `action_set` first and then 401 `auth_invalid`, and a fake WS that never signals. Render, see `action-buttons`, set `document.visibilityState` to visible and dispatch `visibilitychange`, then expect the pair screen and no `action-buttons`. Red today: the buttons stay.
- pytest, `tests/` (state fold): `fold([player_added, session_started, action_set_shown, session_ended]).action_set is None`.

### Bug 2 (medium): End keeps buttons live for the whole summary wait (C10, C11)

`src/dnd/api/sessions.py:162-167` passes `prepare_end` to `engine.transact`. That runs the summary inside the session lock *before* `session_ended` is written: `src/dnd/game/engine.py:566` takes the lock, `:580-581` runs `prepare_end`, then `:584` writes the event. `prepare_end` (`src/dnd/ai/summarizer.py:79-85`) calls the text tool synchronously (`summarizer.py:50-52`), with a 60 s timeout (`src/dnd/ai/text_cli.py:67`). For that time the session is still "playing", so the child devices keep live buttons. A tap waits on the held lock (shown as "..."), and the device is then thrown to pairing. I reproduced it with a 20 s summary delay: the shared screen showed live buttons until 20.5 s after End, and a tap at 1.6 s hung the whole time. **Backend fix:** at the start of End, before the summary, clear the screen (append the `action_resolved` / `encounter_ended` equivalent, or a new "ending" status the child view renders as "The adventure is resting"), or write `session_ended` first and summarize after. Either way End's recovery path must be kept (`recover_end_notifications`). Test (pytest): with a fake text provider that blocks, call End and assert `GET /api/child/view` reports no `action_set` while the summary is still running.

### Bug 3 (medium): lobby pairing status is not live

`src/dnd/api/auth.py:368-377` (`post_pair`) issues the child token but publishes nothing, so the parent's lobby (which re-reads on `session.state`) keeps "No device yet / (not paired)" until a reload. **Backend fix:** publish a `session.state` (or a new `devices`) signal for the session after a successful pair. Test: pair through the API and assert that the parent socket receives a signal and that `paired_seats` includes the seat.

### Bug 4 (high): no way to rejoin a device during play

The backend allows `POST /api/auth/pairing-codes` mid-play (verified), but the parent UI shows codes only in the Lobby (`frontend/src/parent/pages/Lobby.tsx:158`). Combined with sessionStorage tokens (`frontend/src/child/App.tsx:192`), one closed tab locks a child out for the rest of the session. Frontend-only fix: put the device strip with "New code" on Play (Proposal 2).

### Bug 5 (medium): one seat, two devices, invisible

Pairing a second device to a seat does not revoke the first (verified: both showed Pip and both stayed valid after a reload). The parent sees only "Device paired", and the child page has no way to unpair. Fix: show a device count per seat and a "Disconnect this seat's devices" action (backend: a revoke-by-seat route).

### Bug 6 (medium): a new scene leaves the old picture on the children's screens

`src/dnd/game/state.py:160-161` (`_scene_set`) does not touch `main_image_id`. The child view then renders the picture and hides the title (`frontend/src/child/App.tsx:159-170`), so the children see the previous scene's picture under the new scene. Fix (choose one): clear the main picture on a new scene, so the title shows until a new picture is approved; or always show the scene title over the picture on the child screen (frontend only).

### Bug 7 (low): the session name always defaults to "Session 1"

`frontend/src/parent/pages/Setup.tsx:40` (`DEFAULT_FORM.name`). The second and third sessions of a campaign were both offered "Session 1". Fix: default to "Session N+1" from the campaign's session count, which the Setup page already shows ("Moonberry Woods (1 session)").

### Bug 8 (low): renaming a character makes a new character

`src/dnd/api/players.py:103-126` turns the typed name into a new character id, and `src/dnd/game/state.py:143-145` clears the seat's avatar when the id changes. Fixing a typo ("Pip the Brave" to "Pip the Bold") therefore drops the approved avatar and leaves a second saved character ("Pip the Brave" stayed in the lobby's saved list). Fix: a rename that keeps the character id, which is a backend change.

### Bug 9 (low): a "retry?" mark outlives the outage

After a tap while the server was down, the red "retry?" stayed on the button for more than 40 s after the server came back, even though the device had reconnected. Fix: clear the error marks when the view is re-read.

## Proposals

1. **Child screens never show stale buttons** (C10, C9; frontend, plus a backend part for End). Add the Bug 1 watchdog and visibility re-read. When the link has been silent for more than about 10 s, dim the buttons and show a calm "Waiting for the grown-up..." line, read aloud once. Make End clear the child screens *first* ("The adventure is resting" with the avatar) and summarize after. *Backend and wire for the End part.* Action count unchanged; it removes the confusing jump to pairing.
2. **One "Players and devices" strip at the top of Play and Lobby** (C9, C12, C1, C10). One chip per child: avatar, character name, a live device dot (green connected, grey not paired, amber two devices). One tap on a chip opens a small panel with New code (big digits), Rename, Make avatar and Disconnect. The Lobby's player cards collapse into the same chips. *Backend: a pair signal (Bug 3) and revoke-by-seat (Bug 5).* C9 rejoin mid-play: from impossible to 2 taps. C12 rename: from impossible to 3 actions (tap, type, Enter). Avatar: 2 taps plus approval.
3. **Keep devices paired for the next session in the same campaign, or one tap to re-seat them** (C10). Minimum version: "Same players as last time" in the next-session flow fills the seats with the same characters and shows both codes large at once. That takes C10's next-session setup from 8 clicks and 5 fields to 3 clicks and 0 fields. A fuller version would let a device token survive into the next session of the same campaign. *Backend, and a security-model change to review: tokens are now deliberately bound to one session, so ask the operator before choosing it.*
4. **Captioned approval cards** (C6, C12, P8). Every pending picture says what it is ("Scene: The Glow-worm Cave", "Avatar for Pip the Bold"), with its age and an Approve label that names where it goes ("Show as scene" / "Use as Pip's avatar"). When the scene changes while a picture is up, offer "keep this picture" or "show the title" in one tap (Bug 6). Frontend, except the caption data, which is already in `pending_images` (`purpose`, `seat`, `title`).
5. **Turns a pre-reader can see** (C7, C11). "Your turn" fills the child screen's edge with the child's colour, shows the avatar large and is read aloud once ("Your turn, Moss!"). Otherwise the screen shows the current child's avatar small. On the shared screen, highlight the avatar of the child whose turn or set it is. Frontend only.
6. **Shared screen: picks per child** (C11). When a set is for everyone, the shared screen asks "Who is choosing?" (two big avatars), then shows the buttons, so the parent sees "Pip: Climb, Moss: Sing". *Backend change:* picks keyed by seat from a party token.
7. **One-tap resolve** (C7, C2, C8). On the parent's Picks panel, tapping a child's pick resolves with that outcome (Use as outcome and Resolve merged). Keep the free-text "What happens" as optional. That is 1 tap instead of 2, and it removes the silently disabled Resolve.
8. **End and next-session lobby flow** (C10, P12). End sits in a fixed header (it is three screens down on a tablet), with an inline "Ending... clearing the children's screens" state. The Ended page leads straight to "Next session, same players" (Proposal 3). The story stays reachable from Setup (today it is visible only right after End). The default session name increments (Bug 7).
9. **At a glance during play** (C6, C7, C10, C11). A fixed "Children see" mini-preview beside the device strip: the current picture or scene title, the buttons up, who has picked, whose turn. One tap away: Pictures, Encounter, Suggestions. Shelf preparation and character set-up belong in the lobby. Frontend only.

## Keep

- Child buttons: large, clear, "?" reads each one aloud, the pick is shown with a check mark and green, and a tap can change the pick until the parent resolves (`C10-01-buttons-up.png`).
- The approval gate works: nothing unapproved reached a child device, and approvals arrive in under half a second.
- Child devices follow mid-session changes instantly (rename, avatar, scene title, turn).
- The encounter flow: "For" defaults to the child whose turn it is, Resolve advances the turn, and both children see whose turn it is.
- A connected device is cleanly returned to the pairing screen at End, and a reload mid-play keeps a device paired.
- Saved characters are offered in the next lobby, and the returning avatar comes back with the saved character.
