# dollhouses-and-dragons

A local tool that helps one parent run a very loose, kid-friendly tabletop adventure: "Dungeons
and Dragons" in spirit only, with no dice and no rules.

The parent's computer runs the game. It listens to the room with whisper, shows the parent a
control page, and offers story suggestions (scenes, activities, characters, silly enemies, action
choices). The children's devices are browsers on the home network that show each child's avatar
and character name, the current scene picture, and big action buttons that are read aloud.
Nothing made by the AI reaches a child screen until the parent approves it. Each play session is
saved in a folder inside its campaign folder, and the next session continues the story.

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

## First run on Windows

From the repository root in PowerShell, install the project dependencies and download the local voice activity model. Whisper downloads its speech model the first time it runs. To try the app without a microphone, turn off Whisper in session setup.

```powershell
uv sync
uv run python scripts/fetch_models.py
Push-Location frontend
npm install
npm run build
Pop-Location
uv run python -m dnd.main --host 127.0.0.1 --port 8420
```

Open `http://localhost:8420/parent` on the host. Set the parent PIN, then press Ctrl+C in PowerShell. The server requires a PIN before it will listen on the home network.

## Play on the home network

```powershell
powershell -File scripts\launch.ps1
```

The launcher builds the frontend, selects an active IPv4 interface and prints both page addresses. If it picks a VPN or another adapter, pass `-LanIp` followed by the host's home-network IPv4 address. Allow the server through Windows Firewall on the **Private** home network for TCP port 8420. Keep router port forwarding off.

Open `http://localhost:8420/parent` on the host. Create a campaign and session, add a player, and request a pairing code for their seat. On each child's device, use the child address printed by the launcher and enter that seat's code. The parent approves suggestions and pictures during play. End session saves the story and characters for the next game. Press Ctrl+C in the launcher to stop the server.

## Replay a made-up session

With a session open and the microphone pause switch off, run this in a second PowerShell window on the host. The script prompts privately for the parent PIN and feeds the lines through the same transcript pipeline used by Whisper. Set `--minutes 0` to deliver the file immediately.

```powershell
uv run python scripts/replay_transcript.py tests/fixtures/sample_session.txt --minutes 15
```

## Check the providers

`uv run python scripts/smoke_real.py` starts a temporary app with audio disabled. It pairs a child, requests an idea batch and a standing action set, approves a picture, verifies the child can fetch only the approved picture, and ends the session. It measures one idea batch, one standing set, one picture and one session summary. It uses the signed-in Claude and Codex subscriptions and writes provider timings and the result to `.build-step/smoke-real.txt`. Use `--fake` for the offline check; its output is saved separately.

## Data and privacy

- The host stores campaign folders, event logs, summaries, approved pictures and room transcripts under `data/campaigns/`. Keep runtime data, pictures, real transcripts, PINs and tokens out of Git. Use invented characters and places and the labels Child A and Child B in shared examples.
- Speech recognition runs locally. Recent transcribed room speech, steering notes and game context go to the selected text provider (Claude or Codex) when suggestions are requested. The summary provider receives campaign history and game events. OpenAI receives picture descriptions and any reference picture the parent supplies. Explain this to everyone present before enabling the microphone.
- Picture jobs use `DND_WORK_DIR` (default `data/image-jobs`). Use a dedicated folder. `DND_IMAGE_PROVIDER` accepts `codex` or `fake`. `DND_DATA_DIR` changes the runtime data root.
- Codex can leave extra picture copies under `generated_images` inside its configuration directory (normally `.codex` in the home directory, or `CODEX_HOME` when set). The adapter removes a copy only when it can tie that exact file to the current job. Review and remove unwanted remaining copies there.

## Reset a forgotten PIN

Stop the server. Move `app.db` and any adjacent `app.db-wal` and `app.db-shm` files from the runtime data root into a private backup folder. This resets sign-ins, pairing codes and app settings. The campaign folders remain available. Start on loopback, set a new PIN, then restart the LAN launcher and pair the devices again.

## License

MIT. See [LICENSE](LICENSE).
