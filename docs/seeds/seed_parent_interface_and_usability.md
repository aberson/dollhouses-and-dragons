# Seed: usability improvements and a parent interface redesign

Paste everything below the line into a fresh planning window opened in this repository.

---

You are picking up `dollhouses-and-dragons`, a loose, kid-friendly tabletop adventure helper. Read `CLAUDE.md`, `README.md` and `plan.md` (the Decision Inventory at the end records every choice made so far) before anything else.

## Where the project stands

- Version 0 is built: all 14 plan steps are landed on `main` and the observation run M1 passed (`docs/runs/m1-observation-2026-12-30.html`). The play test with the children (M2, issue #14) has not happened yet.
- How it works: the parent's computer runs the server, the microphone transcript and a control page (`/parent`). Children's devices on the home network open `/child` and show an avatar, a character name, a scene picture and large action buttons. Suggestions and pictures are made by the signed-in command-line tools on the operator's subscriptions (no API keys) and reach a child screen only after the parent approves them.
- Parent interface today: `frontend/src/parent/pages/` (Setup, Lobby, Play, Ended) and about twenty components in `frontend/src/parent/components/` (suggestion strip, pending pictures, shelf strip, pre-generate box, steer box, state panel, encounter panel, picks panel, transcript pane, settings, pairing codes, notices). It grew one build step at a time and was never designed as a whole.

## What the operator asked for

"This all seems to work well but it could use some quality of life improvements for usage and a parent interface redesign."

Two pieces of work, in this order:

1. **Find out what bothered him.** He has used the app; you have not. Start the app, walk the whole parent journey yourself (setup, lobby, play, end, next session), then ask him what got in his way. Ask about decisions and preferences only; look up facts yourself.
2. **Redesign the parent interface as one screen system**, then list the usability fixes that fall outside the redesign.

## Known rough edges (starting list, not the full list)

- First start: `scripts\launch.ps1` fails with `lan_bind_requires_pin` on a fresh install. The parent has to start once on this computer only, set a PIN, stop, and launch again. The launcher should handle the first run itself.
- Issue #17: the picture timer asks for a picture 60 seconds after Start, before any scene exists.
- The first suggestion takes about 70 seconds to appear after Start.
- Characters are drawn as different creatures in each scene picture; approved avatars are not used to keep them consistent.
- A picture takes about a minute to make; the parent has nothing to look at while waiting.
- The Play page carries many panels at once while the parent is also running the game out loud. The parent's attention is the scarce resource: the redesign should say what must be visible at a glance, what can be one tap away, and what belongs on another page.
- Accepted review advisories are listed in the closing comments of issues #15 and #16 (for example: Next is not idempotent across two parent windows; one corrupt shelf record fails the whole shelf list; a leftover unapproved picture file is never swept).
- Parent interface on a second device: the parent may want to run play from a tablet or phone, not only the host computer. Ask before assuming.

## Rules that must survive any redesign

- Nothing made by AI reaches a child screen without a parent approval event. The child view is built only from approval events.
- Security model stays: parent PIN, tokens only in the `X-Dnd-Token` header, Host allow-list, the bind guard (no home-network bind without a PIN), pairing codes for child devices, gated `/files`, parent-only routes.
- Privacy: the repository is private until after the first play and a name check. Never commit anything under `data/`, pictures or transcripts of real play. Committed files, commit messages and issues never contain the children's real names or ages, the operator's Windows user name, the computer name, or absolute user-profile paths. Use "Child A" and "Child B" and invented words.
- The children are a pre-reader and an early reader: child buttons stay large and are read aloud; nothing scary.
- No provider web APIs with subscription tokens. Real tool calls only where evidence needs them, as few as possible.
- Storage stays folders-first with the append-only `events.jsonl` per session as the source of truth.

## How to work

- Show before building. For the redesign, make a clickable or static mock-up of the parent screens as a self-contained local HTML page (inline SVG or plain HTML and CSS), walk real moments from a session through it (a suggestion arrives, a picture is pending, both children pick different actions, an encounter turn, session end), and put it beside screenshots of the current pages. Get his approval of the mock-up before any code changes.
- Hand him reading material as a local `.html` file with its full `file:///` link.
- Then write the work as a feature plan with small steps (`### Step N:` blocks, each with a named check), have the plan reviewed, and build through builder lanes with the project's gates: mypy, ruff check, ruff format check, pytest with `DND_DISABLE_AUDIO=1`, frontend typecheck, vitest and build. A planning window does not run the builds itself.
- Changes to wire shapes or view fields: grep every consumer first, and add a test through the production entry point.
- Run locally: `uv run python -m dnd.main --host 127.0.0.1 --port 8420`, then open `http://127.0.0.1:8420/parent`. For a look without spending subscription calls, set `DND_IMAGE_PROVIDER=fake` and use a scratch `DND_DATA_DIR` so the real `data` folder and PIN are untouched. `scripts/replay_transcript.py` feeds a sample transcript into a running session.

## First deliverables

1. A short list of questions for the operator about what got in his way, after you have walked the journey yourself.
2. The parent interface mock-up page with the side-by-side comparison.
3. A prioritised list of usability fixes outside the redesign, each marked "before the first play test" or "after".
