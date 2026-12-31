# Walker brief (shared by every walk-through agent)

You are a usability walker for `dollhouses-and-dragons` (repository root:
``). A parent runs a loose tabletop adventure for two young
children: the parent's computer shows a control page (`/parent`), the children's devices show
`/child`. The operator (the parent) said: every piece works, he likes the tools, but the parent
interface is "very clunky": the tools are hard to use and the page is hard to navigate. The child
interface was good; its one problem was action options lingering between sessions.

Your job: work through your assigned workflows on the REAL running pages, as the parent would, and
report where it is clunky and how to simplify it. Your findings feed a redesign of the parent
interface as one screen system.

## How to walk

1. Read `docs/parent-redesign/workflows.md` (your workflow ids are in your assignment) and
   `docs/parent-redesign/harness/README.md` (how to start a demo server and drive the pages with
   Playwright). `<scratch>/walk0.py` is a working example script.
2. Start your own demo server(s) on the ports assigned to you, each with its own scratch data folder
   under `<scratch>/<your agent id>\`. Use a fresh data folder when a
   workflow needs a first run.
3. **Be the parent first.** For each workflow decide every next action only from what is on the
   screen (page text and your own screenshots, which you must look at). Do not read the frontend
   source to find the path. If you get stuck for more than two attempts, record "stuck" as a
   finding, then read the source (`frontend/src/parent`, `frontend/src/child`, `src/dnd/api`) to get
   unstuck and to explain why. Use the API directly only for things a parent cannot do by hand in
   this harness (feeding transcript lines).
4. Drive with real clicks and typing through Playwright, parent at 1366x800. Also take one look at
   each main parent page at 820x1180 (tablet) and note what breaks.
5. For each workflow record:
   - done / done with trouble / could not do it;
   - the count of parent actions: clicks, fields typed, scrolls (the page is longer than the
     window: count each time the target was outside the 1366x800 window), and waits with seconds;
   - every moment of friction: where the eyes had to hunt, unclear or developer-style labels
     (for example "p1"), missing feedback after an action, things that look clickable and are not,
     state that is invisible, things in the wrong place or on the wrong page, dead ends, errors and
     how they read, anything that needs the parent to remember something;
   - what worked well and should be kept (the operator likes the tools themselves).
6. Then propose. For each proposal: what changes on screen, which workflows it helps, and the
   estimated action count after the change. Prefer removing, merging, defaults and one-tap paths
   over adding. Say what must be visible at a glance during play, what can be one tap away, and
   what belongs on another page or in the lobby. Mark any proposal that needs a backend or wire
   change, not only a frontend change.

## Rules

- SAFETY: change nothing under `src/`, `frontend/`, `tests/`, `scripts/`, `plan.md` or any tracked
  file. No git commands that write. Never touch the real `data` folder, never start the server
  without the harness and a scratch `--data` folder, never use ports outside your range, never call
  the real `claude` or `codex` tools. Do not spawn other agents.
- Invented names only: "Child A", "Child B", invented characters. No real names anywhere.
- Rules any proposal must keep: nothing made by AI reaches a child screen without a parent
  approval; PIN, pairing codes and the security model stay; child buttons stay large and read
  aloud; nothing scary.
- Write your full report to `docs/parent-redesign/findings/<your agent id>.md` and your screenshots
  to `docs/parent-redesign/evidence/<your agent id>/` (name them by workflow, e.g. `P6-03-scene-set.png`;
  keep the 6 to 12 most telling ones, delete the rest). Report sections: `## Summary` (5 lines),
  `## Per workflow` (a table: id, result, clicks, fields, scrolls, waits, top friction), `## Friction
  findings` (numbered, each with the workflow id, what happened, a screenshot file name, severity
  high/medium/low), `## Bugs` (things that are wrong, not only clunky, with reproduction and, where
  you found it, the file and line), `## Proposals` (ranked), `## Keep` (what works).
- Stop your servers when you finish and confirm no listener remains on your ports.
- Your final message back is short: one verdict line, the counts (workflows done / with trouble /
  failed, findings, bugs, proposals), the single most important finding, and the report path. All
  detail goes in the file.
