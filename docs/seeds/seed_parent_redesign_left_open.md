# Seed: what was left open after the parent redesign

Paste everything below the line into a fresh planning window opened in this repository.

---

You are picking up `dollhouses-and-dragons`, a loose, kid-friendly tabletop adventure helper. Read
`AGENTS.md`, `README.md`, `plan.md` and `docs/plans/parent-redesign-plan.md` (section 6 holds every
decision, section 7 the steps) before anything else.

## Where the project stands (31 December 2026)

- The repository is public. Every push is public: sweep anything new for real names, user-folder
  paths, computer names and secrets before pushing, and never commit anything under `data/`.
- Built and on `main`: v0 (Steps 1 to 14) and the first phase of the parent redesign, Steps 15 to
  32, plus five follow-ups added after the operator tried it: 32a (the Play screen matches the
  approved mock-up), 32b (sign-in, setup and lobby take the same look), 32c (an editable picture
  style in Settings), 32d (three picture-rule switches, on by default) and 32e (a description box
  when asking for a picture).
- The operator has used it with real pictures and said it is in a good place. What follows is what
  was left for later. None of it is started.

## Left open

1. **Observation run with the real tools (manual step M3).** Never run. Everything was built and
   checked against fake providers and the demo server. M3 in the plan re-walks the 28 workflows on
   the built pages, so the estimated click counts become measured ones, and runs 15 minutes with
   the real story and picture tools. Things to watch for there: how long the suggested set takes
   to appear and how many text calls it makes; that no picture is made unasked; and that starting
   the app, or creating the next session, can wait up to a minute when the previous session's
   story is still owed (noticed in Step 16, never timed with the real tool).

2. **Steps 33 to 42 of the plan (the second phase).** Not built. Home with "last time" and one
   press for "same players"; the new Get ready screen; pictures for tonight and character picture
   slots; a rename that keeps the character and its picture; rename or redraw during play; the
   Wrap up screen; name ideas only for children without a character; the child screen when the
   host is unreachable; typed text surviving a reload; the wrong-PIN wording. Steps 34 and 35
   replace the setup and lobby pages that Step 32b only restyled. Two small things seen in the
   restyled lobby belong with them: it shows a "Pause microphone" chip where Play shows a status
   chip, and a name idea can still appear for a child who already has a character.

3. **A tone switch for the story helper.** Offered, not built. The helper's instructions are fixed
   to friendly scenes and silly enemies, so its ideas stay sunny even when the picture rules are
   switched off. The operator wanted a spookier look and got there through the picture description
   box; a "gentle / spooky" switch for ideas would cover the story side. Ask him before building:
   it loosens the same kind of rule the picture switches did.

4. **Code review of Steps 17 to 32.** At the operator's word the per-step independent reviews were
   dropped and the builder wrote the code directly. Every step passed the full checks, and the
   coordinator looked at the built screens, but read the code closely only for Steps 15 and 16 and
   the picture work (32c to 32e). A review pass over the rest is owed, with most attention on the
   steps that touch tokens, pairing and the end of a session (19, 24, 27, 31).

5. **The name check.** The plan said the repository would go public after a first play and a name
   check. It went public at the operator's word without the name check. Decide whether the project
   name needs one.

6. **A broken build-helper setting outside this repository.** The Codex build step's helper is
   pinned to a model the account no longer accepts, which is why the builder wrote the code itself
   here. Other Codex builds in the same workspace will stop the same way until the pin is moved to
   the current model. This is a workspace setting, not a change to this repository.

7. **Known items that need the real tools** (from the earlier list, still open): the launcher
   fails on a first run until a PIN is set; the first idea takes about 70 seconds after Start;
   characters are drawn differently in each picture.

## Rules that still hold

- Nothing made by AI reaches a child screen without a parent approval.
- PIN, tokens in the `X-Dnd-Token` header, pairing codes, the gated `/files` route and the bind
  guard stay as they are.
- Public files say "Child A" and "Child B" and use invented names.
- Any step that builds or reshapes a screen needs a look at the built page as part of its
  acceptance: a script that builds a busy state and saves screenshots, and someone comparing them
  with the design. Behaviour tests alone passed on an unstyled page during this work.

## How to work

- Ask the operator which of the items above he wants first; do not assume the order.
- For the demo server and the screenshot and layout scripts, see `docs/parent-redesign/harness/`.
- Checks before any commit: `uv run mypy src`, `uv run ruff check .`,
  `uv run ruff format --check .`, `uv run pytest` with `DND_DISABLE_AUDIO=1`, and in `frontend/`:
  `npm run typecheck`, `npm run test -- --run`, `npm run build`.
