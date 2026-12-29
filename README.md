# dollhouses-and-dragons

A local tool that helps one parent run a very loose, kid-friendly tabletop adventure: "Dungeons
and Dragons" in spirit only, with no dice and no rules.

The parent's computer runs the game. It listens to the room with whisper, shows the parent a
control page, and offers story suggestions (scenes, activities, characters, silly enemies, action
choices). The children's devices are browsers on the home network that show each child's avatar
and character name, the current scene picture, and big action buttons that are read aloud.
Nothing made by the AI reaches a child screen until the parent approves it. Each play session is
saved in a folder inside its campaign folder, and the next session continues the story.

**Status:** planned, not built yet. See [plan.md](plan.md).

## Stack

| Layer | Tool | Why |
|---|---|---|
| Backend | Python 3.12, uv, FastAPI | Local server on the parent's computer |
| Frontend | Vite, React, TypeScript, Zustand | Parent page and child page |
| Speech to text | faster-whisper with Silero VAD | Runs on the parent's computer |
| Story suggestions | `claude -p` (Claude Code command-line tool) | Uses a subscription; no API key |
| Pictures | `codex exec` (Codex command-line tool) | Uses a subscription; no API key |
| Game data | Folders and JSON Lines files | Easy to look at and keep |

## Prerequisites

Windows 11, Python 3.12 with uv, Node 20 or later, the `claude` and `codex` command-line tools
installed and signed in, and a microphone. An NVIDIA graphics card is optional.

## Setup

These commands will work once the build steps in the plan are complete.

1. `uv sync`
2. `uv run python scripts/fetch_models.py`
3. In `frontend/`: `npm install`
4. `powershell -File scripts\launch.ps1`
5. Open `http://localhost:8420/parent` on the parent's computer and
   `http://<that computer's address>:8420/child` on each child device.

## Design in brief

- The parent approves everything. Child screens are built only from approved items.
- Child devices join with a short code; they never need the parent's PIN.
- Each session is an append-only event log; the game state is rebuilt from it.
- Pictures take most of a minute, so they are made in the background and wait for approval.

## Privacy

Game folders, pictures and transcripts stay on the parent's computer and are never committed.
During play, transcribed room speech is sent to Claude and scene descriptions are sent to OpenAI
under the parent's own accounts.

## License

MIT
