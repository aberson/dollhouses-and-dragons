# Fact check: parent-redesign page (page-short.html + page-rest.html)

Reviewer: independent fact-checker, 2026-12-30. Read-only. Sources: the five walker reports,
`workflows.md`, and the code under `src/` and `frontend/src/` as it is on disk now (the project's
working tree has no product-code changes; only `docs/parent-redesign/` and `.claude/` are untracked).

Verdicts: correct / wrong / overstated / unsupported. Line numbers are on-disk lines checked today.

## A. Numbers and tallies

1. **"28 workflows walked on the real pages (15 parent only, 13 parent and child)."**
   Verdict: **correct.** `workflows.md` lists P1-P15 and C1-C13; every one appears in a walker table.

2. **"6 went cleanly, 19 were done with trouble, 3 could not be done by hand."**
   Verdict: **overstated.** The arithmetic holds only if walker-b's P6 counts as trouble:
   done = A:P1, C:P13, D:C2, C5, C8, E:C7 = 6; could not = B:P15, E:C9, E:C12 = 3; the other 19
   are trouble. But (a) walker-b recorded P6 as **"done"** (walker-b.md, Per workflow, P6 row), and
   the page silently re-labels it "trouble" in both the stat and the table pill; (b) "went cleanly"
   overstates the six: each still had friction (C2 "the resolved outcome disappears", C5 "pick
   dropped silently", C8 "Approve silently replaces buttons", P13 "Wrong PIN (wrong PIN...)"); (c)
   P15 is a glance test, not something "done by hand".
   Corrected: "6 were finished without getting stuck (walker-b's P6 is counted here as done with
   trouble, though walker-b marked it done), 19 were done with trouble, 3 could not be done (two
   have no path on the page during play; the glance test failed)."

3. **"0 of 6 glance questions can be answered from the first window of a busy Play page."**
   Verdict: **overstated (minor).** walker-b: "0 of 6 clearly answerable from one window, 2 partial"
   (waiting: partial; microphone: partial and contradictory). Corrected: "0 of 6 can be answered
   clearly (2 only partly)".

4. **"4 windows is how tall the Play page gets (about 3,200 px)."**
   Verdict: **correct.** walker-b 3,000-3,300 px "about four windows"; walker-c 3,169 px. (walker-d
   measured 2,534-2,619 px on its runs; the range is fine as "about".)

5. **"34 · 19 · 10 · 21 clicks, typed fields, scrolls and eye jumps for one ten-minute session."**
   Verdict: **correct.** walker-c C13 totals: 34 clicks (1 dead), 19 fields, 10 scrolls, 21 eye jumps.

6. **"The same ten-minute session on the proposed screens is estimated at about 20 clicks, 10 typed
   fields, no scrolls and about 6 eye jumps."**
   Verdict: **unsupported (disclosed as an estimate).** Only "10 scrolls go to 0 and 21 eye jumps
   to about 6" comes from walker-c (Proposal 1). The 20 clicks and 10 fields are not in any report.
   Corrected: "...about 20 clicks and 10 typed fields (my estimate from the mock-up), no scrolls and
   about 6 eye jumps (walker C's estimate)."

7. **"101 findings."** Verdict: **correct.** Friction findings: A 16, B 21, C 22, D 23, E 19 = 101.

8. **"The five reports listed 34; these are the 24 distinct ones."**
   Verdict: **wrong.** Bug sections: A 7, B 5, C 7, D 6, E 9 = 34 (correct). But those 34 collapse
   to **22** distinct defects, not 24, and the list is not a dedupe of them:
   - It **drops** walker-a Bug 7 (the "Prepare shelf pictures" heading overlapping the Pictures card).
   - It **adds three items that are friction findings, not listed bugs**: F7 (End one click: A
     finding 15, C finding 6), F20 (pending avatar button: E finding 18), F24 (half-typed entry: C
     finding 21).
   - It omits other real defects from the findings (see item 34).
   Corrected: "The five reports list 34 bugs (22 distinct). This list keeps 21 of them, merges two
   stale-status bugs into F21, and adds three defects from the friction findings (F7, F20, F24)."

9. **"Screenshots of today's pages (56)."** Verdict: **correct.** 56 PNG files under `evidence\`
   (A 10, B 11, C 12, D 11, E 12).

10. **Compare caption: "The scene is 1,300 px down, the picture 2,300, whose turn 2,700, the picks
    3,200."** Verdict: **correct.** walker-b P15 table: y=1322, 2299, 2725, 3205.

11. **"Today, the whole Play page (3,169 px tall)".** Verdict: **correct** (walker-c finding 1,
    `C13-23-full-page-3169px.png`).

12. **Loop diagram: "about 11 parent actions, 2 scrolls, roughly 26 seconds to get three typed
    choices on the tablets".**
    Verdict: **wrong (two different measures joined).** walker-d: "The whole loop, **including
    clearing**, drops from about 11 actions with 2 scrolls..." (Proposal 1). Getting buttons up is
    only "1 scroll + 4 fields + 1 click", and its ~26 s is a **human estimate**, not a measurement
    (machine time 6.2 s) (walker-d, Loop timing, C2 row).
    Corrected: "about 11 parent actions and 2 scrolls for the whole loop; just getting three typed
    choices onto the tablets is 6 of them, estimated at about 26 seconds for a parent who is also
    talking (6 s at machine speed)."

13. **Proposed loop: "2 taps with an idea or Yes / No; 6 actions when you type three choices; no
    scrolls".** Verdict: **correct** (walker-d Proposals 1-3: 4 fields + 1 click to send, 1 tap to
    clear; C4 1 tap up, 1 tap down).

14. **Workflow table, "Today's cost" column.** Checked every row against the walker tables.
    P1, P2, P3, P4, P5, P7, P8, P9, P10, P12, P13, P14, P15, C1-C13 all match. Two exceptions:
    - **P6 "6c 8f 1s"**: **overstated (minor).** walker-b measured **0 scrolls** in the run (the page
      opened already scrolled down); 1 is its from-the-top estimate. Write "6c 8f 0 to 1s".
    - **P6 status pill "trouble"**: see item 2 (walker-b: "done").

15. **Workflow table, "Proposed" column, P11 "about 10c 1f 0s".**
    Verdict: **wrong (minor).** walker-c Proposal 4: "about 11 clicks + 1 field + 0 scrolls".

16. **Workflow table, "Proposed" for P14 ("about 5c 1f"), C3 ("2c 3f 0s"), C6 ("4c 1f 0s"), C7
    ("about 9c 1f 0s"), C13 clicks and fields.**
    Verdict: **unsupported.** No walker gives these after-numbers. The table header says "an
    estimate from the mock-up", which is honest, but the reader cannot tell which estimates are the
    walkers' and which are the page author's. Suggest marking author-only estimates.

17. **C1: "The parent page kept saying 'not paired' for up to a minute after the tablet showed the
    character"; F3: "'not paired' for up to a minute, or until reload"; C1 cost "11 to 60 s wait".**
    Verdict: **wrong (understated).** 11 s and 60 s are only walker-d's two runs, both ended by an
    unrelated suggestion arriving. walker-d Bug 1: "With no other traffic it could stay stale
    indefinitely." walker-c Bug 1: B "stays '(not paired)' indefinitely until some other event";
    walker-e: "Only a page reload showed 'Device paired'". Code agrees: `post_pair`
    (`src/dnd/api/auth.py:325-377`) publishes nothing.
    Corrected: "The parent page keeps saying 'not paired' until something unrelated makes it
    refresh (11 s and 60 s in walker D's runs; never, until a reload, in walker E's)."

18. **"Buttons reach both tablets in about 0.14 seconds."** Verdict: **correct** (walker-d: 0.13 to
    0.14 s).

19. **"if nothing has arrived for about 45 seconds"; "up to 60 seconds with the real tool";
    "expire for two minutes" / "120 s wait".**
    Verdict: **correct.** 45 s is walker-e's proposed watchdog; server pings every 20 s
    (`src/dnd/config.py:115`). 60 s is the text tool timeout (`src/dnd/ai/text_cli.py:67`,
    `timeout_s=60`). 120 s card life: walker-b findings 3 and 6, walker-d finding 7.

20. **"a red 'retry?' mark stays on a button for 40 seconds after a short outage."**
    Verdict: **overstated (minor).** walker-e finding 7 and Bug 9: it "stayed for more than 40 s after
    the server came back", after the **server was stopped** (not a Wi-Fi blip). Corrected: "stays for
    at least 40 seconds after the server comes back".

21. **C3: "Child A's screen is blank meanwhile."**
    Verdict: **overstated (minor).** walker-d finding 14: "Child A sees just the scene title, with no
    'Moss is choosing' cue". Corrected: "Child A sees only the scene title meanwhile."

## B. Child screen: lingering buttons

22. **"They linger on a tablet that missed the 'session ended' message (Wi-Fi dropped or the tablet
    slept): it never asks again."**
    Verdict: **overstated.** The mechanism is real and matches the code (item 24). But walker-e
    reproduced only one case: a TCP proxy that stopped forwarding, then left the device's socket
    **open and silent** (walker-e Bug 1, steps 2 and 4). A sleeping tablet was **not tested**. Also
    the child page holds a screen wake lock while paired (`frontend/src/child/App.tsx:42-45, 66`),
    which makes sleep less likely. And when a sleeping tablet's OS closes the socket, `onclose`
    fires on wake, the client reconnects, the server answers 1008, and the device goes to pairing
    by itself (`wsClient.ts:192-194, 249-258`). Corrected: "They linger on a tablet whose connection
    silently died while the session ended (reproduced by cutting the link without closing it, as a
    Wi-Fi drop can; a sleeping tablet may do the same, not tested)."

23. **"1. A tablet that missed the end (the one you saw)".**
    Verdict: **unsupported.** Nobody has evidence of which mechanism the owner saw.
    `workflows.md` C10 only records "action options lingering between sessions". This is the only
    mechanism found that lasts *into the next session*, so it is the likely one, but say so.
    Corrected: "(most likely the one you saw)".

24. **"When a session ends, the server tells each tablet. A tablet that is connected goes to the code
    screen within two seconds. ... it never asks again by itself."**
    Verdict: **correct.** `engine.py:475-479` revokes the session's subscribers before the last
    signal, so the device gets a 1008 close and goes to pairing (`wsClient.ts:253-258`). The client
    keeps no timer of its own. It answers pings (`wsClient.ts:226-233`), reconnects only from
    `onclose` (`:192-194, :249-271`), and `ChildScreen` re-reads only when `reloads` changes
    (`App.tsx:92-112`, which a signal, `ready` or a pick bumps, `:114-126`).

25. **"The server side is correct (the tablet's access is cancelled before the end is recorded)."**
    Verdict: **correct.** `src/dnd/game/engine.py:421-426`: under `pairing_lock`,
    `revoke_session_tokens` runs, then `append_event`. A reconnect to an ended session is closed with
    1008 (`src/dnd/ws/server.py` around 564-570, `child_session_is_open`). The page leaves out
    walker-e's defence-in-depth point: `_session_ended` (`src/dnd/game/state.py:118-121`) clears
    `encounter` but not `action_set`.

26. **"`frontend/src/shared/wsClient.ts` (lines 226 to 233)"** and **"`frontend/src/child/App.tsx`
    (lines 92 to 126)"**.
    Verdict: **correct.** 226-233 is the ping/pong branch. 92-112 is the view fetch effect and
    114-126 the socket effect.

27. **"Fix (child page only, small): if nothing has arrived for about 45 seconds, drop the
    connection and reconnect ..."**, and the short-version **"The fix is small and on the child page
    only."**
    Verdict: **wrong (location).** The watchdog goes in `frontend/src/shared/wsClient.ts`, the **one
    client both pages use** (header comment, lines 1-2; `frontend/src/parent/ws.ts:9,25`
    `ParentWsClient extends WsClient`). So it changes the parent page's socket too, unless it is
    added as an opt-in option that only `ChildWsClient` turns on. walker-e's smallest fix also
    has a backend line (`state.py:118-121`, set `action_set = None`) and a pytest.
    Corrected: "Fix (small, front end): a silence watchdog in the shared socket client (switched on
    for the child page, or for both), plus re-reading the child screen when the tablet wakes or comes
    back online. Optional one-line server safety net: an ended session no longer claims buttons are up."

28. **Is the proposed fix sound? Does it miss a simpler one?**
    Verdict: **correct, but a simpler child-only option is not mentioned.** The watchdog is sound.
    Pings come every 20 s, so 45 s is more than two missed pings. The forced reconnect auths with the
    revoked token, the server closes with 1008, and the existing path runs `clearToken` and
    `onAuthRefused` (`wsClient.ts:253-258`). Note that the visibility/online re-read **alone
    would not fix the reproduced case**: the screen stayed awake and visible. Only the watchdog
    covers it. A simpler alternative that touches only the child page: re-read
    `/api/child/view` on a timer (for example every 30 s) in `ChildScreen`. A 401 already clears the
    token and shows pairing (`App.tsx:107-108`, `onUnauthorized` at `:193`). It costs one small GET
    per tablet per interval and does not touch shared code.

29. **"Two tests that fail today are written out in the walker's report."**
    Verdict: **overstated.** walker-e describes **three** tests (two vitest, one pytest for the state
    fold). They are described as "Red today", but none was written or run, so "fail today" is the
    walker's prediction. Corrected: "Three tests are described in the walker's report; they are
    expected to fail today (not yet run)."

30. **"Ending first writes the story summary with the AI tool, then marks the session ended. For that
    whole wait (up to 60 seconds with the real tool) the buttons stay live, and a tap just hangs."**
    Verdict: **correct.** `src/dnd/api/sessions.py:162-167` passes `prepare_end` to `transact`.
    `engine.py:566` takes the session lock, `:580-581` runs `prepare_end`, and only `:583-584`
    writes `session_ended`. `summarizer.py:79-85` calls `session_summary`, which calls the provider
    synchronously (`:50-52`) with a 60 s timeout (`text_cli.py:67`). A pick goes through
    `transact` too, so it waits on the held lock. Not mentioned: the parent's own actions are
    blocked for the same wait.

31. **"Fix (server): clear the children's screens first, then write the summary."**
    Verdict: **correct (sound), with an unmentioned alternative.** It works if done as a new
    "ending" event or a resolve-equivalent appended before `prepare_end`. The other way
    walker-e offered is not on the page: append `session_ended` first (tokens revoked, devices
    go to pairing in about 2 s) and write the summary afterwards. The summary is already restartable
    from its checkpoint (`summarizer.py:24-29`), and `recover_end_notifications` exists. The cost is
    that the Ended page must wait for the summary separately. Either way the recovery path must be
    kept (walker-e Bug 2).

## C. Fix list F1-F24

32. **F1 "Child tablets keep old buttons after a missed end"; Where: "child page".**
    Verdict: **wrong (Where).** See item 27: shared client plus an optional server line.
    Corrected Where: "child page + shared socket client (server safety net optional)".

33. **F2-F13, F15, F17-F24: description and Where.**
    Verdict: **correct**, with these checks and notes:
    - F2 server: item 30.
    - F3 "Found by all five walkers": correct (A Bug 4, B Bug 5, C Bug 1, D Bug 1, E Bug 3). Its
      "up to a minute" is wrong (item 17).
    - F4: correct. `PairingCodes` is rendered only at `frontend/src/parent/pages/Lobby.tsx:158`; the
      backend issues codes mid-play (walker-e Bug 4).
    - F5: correct. `decide_resolve` adds `turn_advanced` (`src/dnd/api/play.py:231-237`), and the
      page says nothing (walker-c Bug 2).
    - F6: correct (walker-d Bug 3; `suggester.py:291` `decide_show` replaces the set).
    - F7: correct (A finding 15, C finding 6; no confirm in `frontend/src/parent`). It is a friction
      finding, not a listed bug (item 8).
    - F8: correct (`MicPause.tsx:14` label from `paused` only; walker-b Bug 2).
    - F9: correct. `parse_batch` flags the batch (`src/dnd/ai/suggester.py:88-97`) and `tick`
      publishes the notice (`:191-197`), even when valid cards are queued.
    - F10: correct (`state.py:160-161` leaves `main_image_id`; `child/App.tsx:159-170`; walker-b
      Bug 1, walker-e Bug 6).
    - F11: correct (`Setup.tsx:40`). "One line" is optimistic: the next number has to come from the
      campaign's session count, which the page already shows.
    - F12: correct. `ActionSetEditor.tsx:86` has the placeholder, and the server accepts an empty
      prompt (`play.py:199` `allow_empty=True`).
    - F13: correct (walker-c Bug 5, walker-d Bug 6).
    - F15: correct (`players.py:103-125` slug id; `state.py:143-145` clears the avatar).
    - F17: correct (walker-a Bug 6; `parse_batch` drops unknown seats but not named ones,
      `suggester.py:93-94`).
    - F18: correct, with its hedge (walker-c Bug 7).
    - F19: correct (walker-b Bug 4).
    - F20: correct (walker-e finding 18). It can be done on the parent page alone because
      `pending_images` already carries `purpose` and `seat` (`state.py:333-339`).
    - F21: correct but **incomplete**. "Steering note saved." (walker-b Bug 3 / finding 5) and
      "Pictures queued." (walker-a finding 11) also never clear.
    - F22 (`pinForm.ts:102`), F23 (walker-e Bug 9), F24 (walker-c finding 21): correct.

34. **F14 "A saved character's approved avatar is not attached in the next session" (server, before
    the second session).**
    Verdict: **wrong as a general statement.** walker-a Bug 1's cause ("a player starts with
    `avatar_image_id: None` ... the campaign-level avatar file is never used") is contradicted by
    the code. When a saved character is set, `Engine.transact` calls `returning_avatar` and appends
    an `avatar_approved` event (`src/dnd/game/engine.py:588-604`;
    `src/dnd/storage/campaigns.py:226-239`). walker-e Keep: "the returning avatar comes back with
    the saved character." The avatar is attached only if the character's record has
    `approved_avatar_id`. That is written only by `save_characters` at End, for each seat's
    character **at End** (`campaigns.py:210-223`). walker-a's character "Luna Sparklehoof" was
    renamed away in the same session (walker-a P4, Bug 2). The mid-session copy in
    `engine.py:443-454` writes the avatar file and `avatar` field but no `approved_avatar_id`. So the
    saved list shows an `avatar_url`, yet the avatar is never re-attached. This is most likely a
    consequence of F15, not a separate general bug.
    Corrected: "An avatar approved for a character that is no longer that child's character at End
    (for example after a rename) is listed as saved but not re-attached later. Fold into F15."

35. **F16 note "A new code should sign the old tablet out".**
    Verdict: **unsupported.** walker-e Bug 5 proposes "a device count per seat and a 'Disconnect this
    seat's devices' action (backend: a revoke-by-seat route)". The page's mechanism is its own idea.
    Label it as such.

36. **Real defects in the five reports that are missing from the list.**
    Verdict: **wrong (the list is not complete).** Missing:
    - walker-a Bug 7: the "Prepare shelf pictures" heading overlaps the Pictures card (low; the
      redesign removes it).
    - walker-c finding 15: after Child A is seated, "Saved characters: Luna Sparklehoof" appears in
      **Child A's** card, so tapping it would change Child A's character instead of seating Child B
      (medium).
    - walker-d finding 4: after "Approve avatar", the parent's player card goes back to "Reference
      picture ... Make avatar" and no longer shows the approved avatar.
    - walker-e finding 7 / variant table: with the host stopped, child screens look fully live
      (nothing dimmed, no "waiting"). F23 covers only the "retry?" mark.
    - walker-e Bug 1 part 3: `state.py:118-121` keeps `action_set` after `session_ended`
      (defence in depth).
    - walker-d finding 19: suggestion cards stay showing "0s left" (low).

37. **Footnote: "the picture timer firing before any scene exists (issue #17; a walker saw its
    effect, an untitled picture arriving mid-encounter)".**
    Verdict: **wrong (two observations merged).** The mid-encounter automatic picture is walker-c's
    (C13 rows 57, finding 12). The scene "The Castle Gate" had been set at row 14, so that picture was
    **not** a before-any-scene picture. The issue #17 effect was seen by walker-e (C6, finding 9):
    "The first one was made by the 60 s timer before any scene existed and went to the shelf as
    'Scene picture'". Corrected: "(issue #17; walker E saw its effect: a timer picture made before
    any scene, shelved as 'Scene picture'. Separately, walker C had a timer picture arrive
    mid-encounter.)"

## D. "What the redesign needs from the server"

38. **"Not now" -> "A way to dismiss an idea (today: approve, or wait for it to expire)".**
    Verdict: **correct.** The suggestion routes are only `steer`, `suggest-now` and
    `suggestions/{id}/approve` (`src/dnd/api/play.py:344-370`). `Suggester` has `approve` but no
    per-card dismiss (`discard_pending`, `suggester.py:248`, only clears the queue on pause).

39. **"Take down" -> "Allow finishing a round with no outcome text".**
    Verdict: **correct.** `post_resolve` runs `clean_text(body.outcome, "outcome")` without
    `allow_empty` (`play.py:331`). Compare the prompt at `play.py:199`.

40. **Picture rows -> "Waiting pictures carry what they are of, when they were asked for, and who
    asked".**
    Verdict: **correct**, with a nuance. `pending_images` entries carry `image_id`, `purpose`,
    `seat`, and `title` **only for shelf pictures** (`state.py:333-339`). A scene picture's title is
    kept in the fold-internal `pending_scene_titles` (`state.py:303, 329-330`), which `to_dict`
    does not send (`state.py:75-92`). There is no request time and no auto/manual flag. (walker-e
    Proposal 4's "caption data ... already in `pending_images` (purpose, seat, title)" is only
    partly right.)

41. **"Keep for later" -> "Approve a picture into tonight's pictures without showing it".**
    Verdict: **correct.** Approving a `scene` picture always sets `main_image_id`
    (`state.py:374-376`).

42. **"Connected the moment a tablet pairs; last seen" -> "Tell the parent page on pairing (F3)".**
    Verdict: **wrong (incomplete).** Publishing on pair (F3) only refreshes `paired_seats`.
    `paired_seats` is "seats that hold a live child token" (`src/dnd/core/auth.py:242-256`), not
    sockets that are connected. A tablet whose tab closed (C9) or whose link died (C10) still reads
    "paired". "Connected" and "last seen" need a new server field: per-seat socket presence and
    last-message time from the WebSocket hub. The same applies to Idea 5 ("shows as connected the
    moment it pairs") and the C9 chip.
    Corrected row: "Tell the parent page on pairing (F3), and report each seat's live connection
    and last-seen time (new)."

43. **"Just now" line -> "The parent view lists finished rounds (today only in the event log)".**
    Verdict: **correct.** `_action_resolved` sets `action_set = None` (`state.py:285-291`), and
    `to_dict` has no round history (`state.py:75-92`).

44. **Tablet address -> "The parent view carries the home-network address".**
    Verdict: **correct.** `build_parent_view` (`src/dnd/game/views.py:176-187`) has no address
    field, and no route or frontend code computes one (grep for LAN/host-address helpers found
    none).

45. **Rename row -> "F14 and F15".**
    Verdict: **wrong (follows item 34).** The server change is F15, a rename that keeps the
    character id. Avatar return already exists.

46. **"Start Session 3 with the same players" -> "Possible from the page with existing calls".**
    Verdict: **correct** (walker-a Proposal 1). The parent view already includes `story_so_far` and
    `saved_characters` (`views.py:184-185`).

## E. "Stays" / "kept" claims

47. **"the approval gate (in every run nothing unapproved reached a child screen)".**
    Verdict: **overstated.** walker-b, walker-d and walker-e state it outright (walker-e checked
    the DOM and `/api/child/view`). walker-c hedged: "as far as I could see". walker-a's report says
    nothing about it. Corrected: "in the four walks that checked it, nothing unapproved reached a
    child screen".

48. **Other keeps: "the private 'only you see it' detail on scenes and characters; the steering note
    with 'idea now'; preparing pictures before play...; 'use as outcome'...; the turn-based default;
    the big pairing code; the PIN screens".**
    Verdict: **correct**, with two wording slips. The private detail is on scene, activity, NPC and
    enemy fields (walker-b Keep); "characters" could be read as the children's characters, which
    have no private detail. Write "on scenes and story characters". The button is **"Suggest now"**,
    not "idea now".

49. **Idea 1: "Today that story is shown once and never again, and every session starts from an empty
    form named 'Session 1'."**
    Verdict: **correct** for the pages (walker-a finding 1, walker-e finding 19, walker-c finding 14).

50. **"Nothing here is committed to the repository yet, and no product code was changed."**
    Verdict: **correct.** `git status` in the project shows only `.claude/` and
    `docs/parent-redesign/` untracked, and no changes under `src/` or `frontend/`.

## Verdict counts

- correct: 27 (items 1, 4, 5, 7, 9, 10, 11, 13, 18, 19, 24, 25, 26, 28, 30, 31, 33, 38, 39, 40,
  41, 43, 44, 46, 48, 49, 50; item 14's other 27 table rows also match)
- wrong: 11 (items 8, 12, 15, 17, 27, 32, 34, 36, 37, 42, 45)
- overstated: 8 (items 2, 3, 14, 20, 21, 22, 29, 47)
- unsupported: 4 (items 6, 16, 23, 35)
