# Independent review of the parent-redesign mock-up

Reviewer: independent mock-up reviewer, 2026-12-30. Inputs: the mock-up in
`docs\parent-redesign\parent-redesign.html` (frame `#frame`,
moments `#moments`, explainer `#say`), `workflows.md`, and the Summary sections of walker-a to walker-e.

Method: Playwright with headless Chrome at 1366x800 and 820x1180. The window was scrolled so the top
of the mock-up frame sat at the top of the window. I clicked through every screen and moment, measured
element positions (relative to the top of the frame) and read the mock-up's script to explain what I
saw. Scripts, the log and screenshots are in `<scratch>/review-mock\`
(`drive.py`, `run.out`, `w1366-*.png`, `w820-*.png`, `s-*.png`). Read-only: no project file changed
except this report.

**Verdict:** the Play layout is a real step forward: the top bar answers most of the glance questions,
and ideas get three answers. But the mock-up breaks its own main promise ("nothing above your cursor
moves"). It has a hole in the approval gate ("Change first"). Its fastest controls drop a child's pick
without asking. Five of the 28 workflows are not shown at all, even though the page gives a "Proposed"
cost for each of them.

Counts: covered and clear **7** · covered but unclear **15** · not shown **5** · makes it worse **1**.

## 1. The 28 workflows

Taps count clicks inside the mock-up (typing is shown separately as "f"). "n/a" means there is no path
to count.

| Id | Verdict | Taps | Note |
|---|---|---|---|
| P1 | not shown | n/a | Home assumes a campaign already exists. "+ New campaign" is not wired, and there is no PIN set-up screen and no first-session form. The page's "8c 5f 0s" is not backed by any mocked screen. |
| P2 | covered and clear | 1 | Home shows "last time" with the story and one big "Start Session 3 with the same players". The "Earlier" session cards can't be opened, but P2 does not need them. |
| P3 | covered but unclear | 1 + ? | The same players come already seated. "Other character" does nothing (no handler, no message). No AI name idea is shown. "Players: Change" on Home does nothing, so adding or removing a child is not shown. |
| P4 | not shown | n/a | There is no make / reject / redo / approve flow for an avatar. "New picture" on Get ready does nothing, and "New picture of the character" in play says "Not wired". The name box on Get ready can be edited, but nothing says whether this saves, or whether the avatar is kept (the walkers' F15). |
| P5 | covered but unclear | prep 1 per picture; show 2 | "Make it" always makes the castle, whatever is typed. Its "making… 0:12" never moves and never finishes, and no approve tick ever appears, although the text says "waits here for your tick". During play, showing a picture takes 2 taps (Pictures tab, then the thumbnail). |
| P6 | covered but unclear | about 4 + 2f; friend and enemy not shown | Story tab: Scene + Set, Activity + Set. **Set scene wipes an activity typed just before and jumps to the Pictures tab** (s-B). "+ Add" for who is here is not wired, so a friend or enemy can only come from an AI idea. |
| P7 | covered and clear | 4 + 1f | Steer box + "Idea now", Use, Change first, Not now, and "Helper told: …" stays on screen. Caveats: Change first on a scene idea goes live at once (problem 3), and new ideas land at the bottom of the tray (problem 5). |
| P8 | covered but unclear | 4 | Pictures tab, "Picture of this scene", a timer in the tray ("0:38 so far · usually about a minute": good), Show the children, Delete. But the finished picture joins the bottom of the tray. In the busy state its row is at 824 to 962 px, below the 800 px window. The mock delivers a picture with the wrong title (bug M1). |
| P9 | covered but unclear | 1 for ideas | Ideas: Off / Calm / Normal / Busy takes one tap and works. How often pictures come is not on Play: Settings is not wired, and Home's "Pictures: Change" does nothing. Changing which AI tool writes ideas is not shown. |
| P10 | covered and clear | 2 | The microphone pill toggles between "Listening · heard 4 s ago" (green) and "Microphone paused" (amber). One control, one state. It has the same pill shape as Child A, Child B and Settings, so it is easy to miss that it is a control. |
| P11 | covered but unclear | 8 (Turns, Start, Next ×5, End) | The order says "tap to add, in order", but nothing is tappable: the order is fixed as Pip → Grumble → Luna. Adding the goblin is not shown. Next names who comes after (good). |
| P12 | covered but unclear | 3 tonight + 1 next week | End session → End the session → Wrap up (story, tonight's choices) → Done. Afterwards Home still says "last time (Session 2)" and "Start Session 3", not Session 4 (bug M6). |
| P13 | not shown | n/a | The PIN screen, a wrong PIN and recovery after a closed tab are not mocked. The page says "same as today". |
| P14 | not shown | n/a | "One shared screen" in Home options does nothing. No shared-screen Get ready or Play layout exists. |
| P15 | covered but unclear | 0 | 4 of the 6 questions are clean and 2 are partly answered at 1366x800. The page claims 6 of 6. See section 2. |
| C1 | covered and clear | 0 | Get ready shows the address and a large code. The row turns to "Connected" by itself, and the footer pill agrees. A code typed wrong happens on the child side (not in scope). |
| C2 | covered and clear | 2 + 4f | Type the question and 3 choices, Show buttons, faces appear on the picks, tap the choice that happens. Caveats: a stray tap on a choice ends the round with no undo (problem 4), and there is no optional "what happened" text. |
| C3 | covered but unclear | 2 + 2 | For: Luna, then Show. Pip's tablet reads "Luna is choosing" (good). Sending to Pip then removes Luna's buttons. The button says only "Replace the buttons" and does not say Luna's will go. |
| C4 | covered and clear | 2 | Yes / No, then Take down. Both one tap. But Yes / No also wipes picks without asking (C5). |
| C5 | **makes it worse** | 1 | Typed buttons: the main button's label changes to "Replace (a pick will be dropped)", but it does not ask. **Yes / No and "Again" replace the buttons and drop the pick with one tap and no warning** (log: "1 of 2 picked" → "0 of 2 picked"). Today the parent at least had to type two fields first. Only the idea path asks first. |
| C6 | covered but unclear | 2 | Use a scene idea, then the "Picture is still …" warning and the Pictures tab opens by itself, then tap the cave. Nothing unapproved reaches the small tablets, but "Change first" makes an AI scene live without Use (problem 3). |
| C7 | covered but unclear | per turn 1 | The small tablets show "Your turn!" or "Pip's turn". But in the busy state, and with any typed or one-tap buttons, Luna's tablet shows live buttons under "Pip's turn". That is a contradictory screen for a pre-reader (problem 6). |
| C8 | covered and clear | 2 | Idea "Show buttons", picks, tap the choice that happens. It asks first if picks would be lost. This is the best path in the mock-up. |
| C9 | covered but unclear | 2 | Child chip, then "New code (tablet closed or swapped)", then a code appears. The mock can't finish reconnecting (no moment for it on Play), and the small tablet keeps showing content as if connected. Fixing a tablet paired to the wrong child is not spelled out. |
| C10 | covered but unclear | 2 + 1 + 1 | Ending asks once, and Wrap up says the tablets went back to the waiting screen. Done → Home → Start → Get ready, where the codes show again. Home is stale afterwards (M6). The child-side lingering bug can't be seen in a parent mock (expected). |
| C11 | not shown | n/a | There is no shared-screen layout and no shared-pick display. |
| C12 | covered but unclear | 2 (entry only) | The child chip shows "Rename character" and "New picture of the character", but both are "Not wired". No avatar approve step is shown. |
| C13 | covered but unclear | estimate only | The core loop really is short (2 taps with an idea or Yes / No). But the "about 20c, 0 scrolls, 6 jumps" estimate leaves out what is not mocked (avatar, adding characters, a prepared-picture approval). It also ignores the layout shift in problem 1. |

## 2. Glance test (P15), "Jump to a busy moment", one 1366x800 window at the top of the frame

Screenshot: `w1366-07-busy.png`. The frame is 956 px tall in this state.

| Question | Answered? | Where / why |
|---|---|---|
| What scene do the children see? | **Yes** | Top bar Scene: "The Jellybean Bridge", with the activity under it. |
| What picture? | **Partly** | Only as a 100x46 thumbnail inside each small tablet. Its caption is 9 px text. With real pictures there would be no caption, only something to recognise. No "Picture:" line appears in the Scene column unless picture and scene differ. |
| What buttons are up and who has picked? | **Yes** | Buttons up shows the question and 3 choices. A "P" disc sits on "Tiptoe across", with "1 of 2 picked". The child appears only as a letter disc, and the top-bar chips call the same child "Child A" (problem 8). |
| Whose turn is it? | **Yes** | Turn: Pip, Round 1, "Next: Grumble". |
| Is anything waiting for me? | **Partly** | "Waiting for you · 3" is in the tray header (not the top bar). The count leaves out the picture being made: 3 is shown against 4 cards. The waiting picture and its Show button are at 824 to 962 px, below the window. After three more arrivals the header reads 6, but only 2 cards can be seen. |
| Is the microphone on? | **Yes** | "Listening · heard 4 s ago" pill. |

**Result: 4 clean, 2 partly answered (not the 6 of 6 the page claims).** At 820x1180 it is worse: the
grid folds to one column, the top bar alone is 476 px tall, and the whole Waiting tray starts at
1,211 px, below the window. "Anything waiting?" can't be answered without scrolling there.

## 3. Approval gate check

- Ideas and pictures in the tray reach the small tablets only through Use, Show buttons or Show the
  children. Keep for later does not show. Good.
- **Hole:** "Change first" on a Scene or Activity idea writes the AI text into the live scene or
  activity at once (`acts.edit`: `s.scene=it.title`). The top bar changes to "The Glow-worm Cave"
  while the explainer says "Loaded into the Story tab to change before it is set" (`s-A-changefirst-scene.png`).
  The small tablets don't show the scene title today. But the scene is approved child-view state,
  and decision PR6 (a) would put the title on the child screen. Built as mocked, this is an AI line
  reaching the child view with no "Set" tap.
- Typed scene text also goes live without Set: the input writes state on every keystroke, and the
  next tap anywhere shows it in the top bar (log C). This is parent text, not AI, but it means "Set"
  is decorative.
- Not shown: approving an avatar, and approving pictures prepared on Get ready. "Ready" there is not
  marked as approved, yet a "Ready" picture is one tap from both tablets in the Pictures tab.

## 4. Problems, ranked by severity

1. **The work area jumps under the cursor, the exact complaint the redesign exists to fix.** The top
   bar grows from 123 to 236 px when buttons go up, and shrinks again when they come down. Everything
   below moves 113 px: "Show buttons" moved from 465 to 578 px between two taps. The child panel
   (+113 px), the "Just now" line (+26 px) and the End confirmation (+~90 px) are all inserted above the
   composer and tray.
   *Change:* give the top bar a fixed height, with room for 4 choices (show "No buttons up" inside the
   same box). Show the child panel and the End confirmation as pop-overs anchored to their chips. Put
   "Just now" inside the top bar's Buttons column, where the round just finished.
2. **The fastest controls drop a child's pick without asking.** Yes / No and "Again" replace live
   buttons in one tap. The composer button only changes its label ("Replace (a pick will be dropped)").
   The idea path does ask. This is the walkers' F6, made easier to trigger.
   *Change:* one rule for every path. If any pick is in, show the same yellow "Pip has already picked.
   Replace anyway / Keep the current buttons" box before replacing. Name the child in the label:
   "Replace (Pip's pick will be lost)".
3. **"Change first" bypasses the approval tap for scenes and activities** (section 3).
   *Change:* "Change first" loads the idea into the Story fields as a draft, marked "Not on the screens
   yet". Only Set makes it live. Story inputs should not change state until Set.
4. **A stray tap on a choice ends the round for both children, with no undo.** The choice rows in the
   top bar look like answers to pick. One tap records the round, clears both tablets and moves the
   turn on, even at "1 of 2 picked". The only hint is a hover title and a 13 px line.
   *Change:* give each row a separate small "This happens" button (or ask "End the round with 'Bounce
   across'?" while picks are missing). Add a 5-second "Undo" to the "Just now" line, and an optional
   "What happened?" box (decision PR4).
5. **New things in "Waiting for you" go where the parent can't see them.** New items join the bottom
   of a 470 px box that scrolls inside the page. In the busy state the picture the parent asked for is
   below the 800 px window. The count leaves out the picture being made, and the count is not in the
   top bar. On the 820 px tablet the whole tray is below the window.
   *Change:* newest at the top, with "Picture being made" pinned first. Add a "3 waiting" badge to the
   top bar that jumps to the tray. Size the tray to the window. On narrow screens, put the tray
   straight under the top bar, or in a top-bar drawer.
6. **Turns and buttons disagree.** "Start turns" says "new buttons go to the child whose turn it is".
   Typed buttons, Yes / No and Again still go to everyone, and during Grumble's turn an idea's buttons
   also go to everyone. So Luna's tablet shows live buttons under "Pip's turn".
   *Change:* while turns run, "For" follows the turn ("For: Pip, their turn") unless the parent picks
   Everyone. When the buttons are for everyone, the tablets should say "Everyone's turn", not "Pip's
   turn".
7. **Five workflows are not mocked, but the page gives each one a proposed cost** (P1, P4, P13, P14,
   C11). Rename, a new avatar during play, Settings and "+ Add" are "Not wired".
   *Change:* mock at least avatar make → reject → approve, and the shared-screen Get ready and Play
   states (they decide layout). Mark the costs of unmocked workflows "not mocked" in the 28-workflow
   table.
8. **Three names for one child.** The top-bar chips say "Child A / Child B". The small tablets, "For",
   the turn and the Next button say Pip / Luna. The pick markers are "P" / "L" discs. A tired parent
   has to translate.
   *Change:* the chips show the avatar and "Pip". "Child A" appears only on Get ready, under the
   character.
9. **The four step tabs can be clicked freely mid-play.** "Wrap up" shows "Session 3 is saved" without
   ending or asking. "Home" throws the session state away in the mock. In the End confirmation,
   "End the session" is the filled main button.
   *Change:* during play, show the steps as a progress line, not as tabs. Wrap up is reached only
   through End. Make "Keep playing" the main button in the confirmation.
10. **Preparing pictures on Get ready never shows the approval.** The text promises "waits here for
    your tick", but no tick exists, and "Ready" doesn't say "approved".
    *Change:* each finished picture gets "Looks good / Try again / Remove", and the label reads
    "Approved", not "Ready".
11. **Set scene throws away the activity just typed and switches tab.** This punishes the natural
    order (type both, then Set).
    *Change:* Set scene leaves the activity alone (or asks "Clear the activity too?"). Offer "Show a
    matching picture" as a button next to the stale-picture warning instead of switching tabs.
12. **Things the parent needs during play are 2 taps away or below the window.** Showing a prepared
    picture (Pictures tab, then thumbnail), "Picture of this scene" (tab, then button) and starting
    turns (tab, then Start) take 2 taps. In the busy state, "Who is here", "+ Add" and "Adventure" are
    below 800 px.
    *Change:* put a picture strip (tap to show) in the top bar's Scene column, and "Picture of this
    scene" beside the stale-picture warning.
13. **Wording.** "Not now" deletes an idea for good, while pictures say "Delete": use "Throw away" for
    both, or make "Not now" really bring it back later. "a pick will be dropped" should say "Pip's
    pick will be lost". "tap the choice that happens, or Take down" should say "Tap what happens in
    the story, or take the buttons down". "Idea now" should say "Give me an idea". "Free play" should
    say "No turns". "made by itself" should say "made by the timer". "New code (tablet closed or
    swapped)" is fine. Nothing developer-style was left, apart from the bare IP address, which is
    needed.
14. **How often pictures come can't be changed during play** (only ideas have a speed control).
    *Change:* add "Pictures: When I ask · Every 5 min" next to the Ideas speed control, which matches
    decision PR5 (b).
15. **Small type and small targets.** The small tablets use 9 to 10 px text. Small buttons, chips and
    choice rows are 31 to 35 px tall, which is fine with a mouse but under the 44 px tap size if
    decision PR2 (b) (parent on a tablet) is chosen.
    *Change:* make the small tablets about 160 px wide with an 11 px floor. Use a 44 px minimum on any
    touch layout.
16. **A disconnected tablet still looks live.** After "New code", Child A's small tablet keeps showing
    the scene and buttons.
    *Change:* grey out the small tablet with "Not connected · code 5538".

## 5. Mock-up bugs (the mock itself)

| # | Bug | Evidence |
|---|---|---|
| M1 | "Picture of this scene" on the Jellybean Bridge arrives as "The Pillow Fort Castle". `moments.picarrive` maps any scene other than the cave or the castle to the castle. | log E, `s-E-picture-wrong-title.png` |
| M2 | Get ready "Make it": the timer is frozen at "making… 0:12", it never finishes, and the typed text is ignored (always the castle). | log L, `w1366-04-ready-pairedA-making.png` |
| M3 | Ten buttons have no handler and do nothing silently: Home options (One per child, One shared screen, Edit, Turn off, Change ×2) and Get ready (New picture ×2, Other character ×2). Other unwired buttons (Settings, + New campaign, + Add, Rename character, New picture of the character) explain "Not wired". This is inconsistent. | BUTTONS lines in `run.out` |
| M4 | The "Home" tab mid-play runs `fresh()`, which wipes buttons, turns, the tray and tonight's choices. | log H |
| M5 | The "Wrap up" tab mid-play shows "Session 3 is saved" without ending or asking. | log G, `s-G-wraptab-noconfirm.png` |
| M6 | After Wrap up → Done, Home still says "last time (Session 2)" and "Start Session 3". | log G |
| M7 | Story inputs write state on every keystroke. Scene "Set" only clears the activity and switches tab. Activity "Set" does nothing. | logs B, C |
| M8 | "Change first" on a scene sets it at once (the explainer says the opposite) and keeps the old activity, while Use clears it. | log A |
| M9 | The "Start turns" explainer says buttons go to the turn's child. Typed buttons, Yes / No and Again ignore the turn, and idea buttons during Grumble's turn go to everyone. | log D |
| M10 | Yes / No and Again drop picks without asking. The composer's "Replace" does not ask either. | log I, J, YN lines |
| M11 | "Use a different device" says "A fresh code is shown" but shows the same code (4104 and 7352 are fixed in the script). | `childRow` in the script |
| M12 | After "New code" during play, nothing can reconnect the child (the pairing moments exist only on Get ready). The chip stays grey and the small tablet still shows content. | log F, `s-F2-devcode.png` |
| M13 | The "Waiting for you" count leaves out the picture being made (3 shown, 4 cards). | `w1366-07-busy.png` |
| M14 | After one use, "Again: Yes or no?" appears beside the "Yes / No" button, a duplicate. | `s-F3-endconfirm.png` |
| M15 | "Change first" on a buttons idea overwrites a half-typed composer (`s.comp={…}`) and removes the idea from the tray, with no way back if the parent changes their mind. | the script, `acts.edit` |
| M16 | The Turns tab says "tap to add, in order", but nothing there is tappable. | `tools()` in the script |
| M17 | "Picture of this scene" is greyed out while one is being made, with no reason given and no cancel. | the script, `picnow` |

There were no JavaScript errors at either size.
