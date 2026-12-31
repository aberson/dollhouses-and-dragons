# dollhouses-and-dragons - plan (v0: thin full loop)

Status: READY TO BUILD 2026-12-29. Reviewed (`/plan-review --autofix`, findings in
`docs/plan-init/plan-review-findings.md`); every finding is folded in below. Operator approved the
summary and chose a private GitHub repository. Wrapped; issues #1 to #14 created. No code yet.

## 1. What This Is

dollhouses-and-dragons helps one parent run a very loose, kid-friendly tabletop adventure
("Dungeons and Dragons" in spirit only: no dice, no rules). The parent's computer (the **host**)
runs a local server, listens to the room with whisper, and shows the parent a control page. The
children's devices are browsers on the home network that show each child's avatar and character
name, the current scene picture, and big multiple-choice action buttons. An AI helper reads the
live transcript and the game state and offers suggestions (new scenes, activities, characters,
enemies, action choices); nothing reaches a child screen until the parent approves it. Play is
saved as **Campaign** folders that hold **Session** folders (events, transcript, pictures,
summary), and a new session picks up the story and characters of the previous one.

Users: one family, on one home network. It is a local tool, later published as a public source
repository; it is not a hosted service.

**v0 definition of done:** the operator plays one real session with two children end to end:
create campaign and session, add players with approved avatars, play with whisper, suggestions,
approved pictures and action buttons, then end the session and see it saved.

**Out of scope for v0** (see section 9 for the deferred list): web-search avatars, picture icons
on each action button, automatic detection of a natural stopping point, dice or rules, accounts,
internet hosting, phone apps, voice output beyond the browser's built-in read-aloud.

Proposal: docs/plan-redline/plan-proposal.html

## 2. Stack

| Layer | Tool | Why |
|---|---|---|
| Backend | Python 3.12 (`.python-version` pins it; the host default is 3.14), uv, FastAPI, uvicorn (single worker) | Same as toybox, so its modules copy over with a rename |
| Backend libraries | `argon2-cffi` (PIN hash), `Pillow` (picture checks and downscaling), `python-slugify` (ids), `python-multipart` (upload), `pydantic` | Used by the copied toybox modules and section 3 |
| Realtime | WebSocket envelope + in-process pub/sub | Copied from toybox (`ws/`, `core/pubsub.py`) |
| Frontend | Node 20 or later, Vite 5, React 18, TypeScript 5, Zustand 4; routes `/parent` and `/child` | Same as toybox (`frontend/package.json`: react ^18.3.1, vite ^5.4.0, zustand ^4.5.0, vitest ^1.6.0) |
| Speech to text | `sounddevice` host microphone, Silero VAD on `onnxruntime`, `faster-whisper` model `small` (CUDA, CPU fallback) | Copied from toybox `audio/` (deps there: sounddevice>=0.5.5, onnxruntime>=1.25.1, faster-whisper>=1.2.1, numpy>=2.4.4) |
| Text AI | A `TextProvider` interface with two adapters: `claude -p` (Claude Code CLI) and `codex exec` (Codex CLI), both on the operator's subscriptions. Provider and model are chosen per task on the settings page (section 4, Settings) | Spiked 2026-12-29 with Claude Haiku: 4 well-formed JSON suggestions in 8 s. The Codex text path is proven in Step 9 |
| Image AI | `codex exec` (Codex CLI image tool, the operator's OpenAI subscription) behind an `ImageProvider` interface | Spiked 2026-12-29: one storybook picture in 44 s, exit 0, no API key |
| Game data | Folders and JSON Lines files under `data/campaigns/` | Operator asked for campaign and session folders; easy to inspect and prune |
| Auth data | SQLite file `data/app.db` (PIN hash, device tokens, pairing codes) | Lets toybox `core/auth.py`, `core/pin.py` copy with little change |
| Tests | pytest (fake providers, audio disabled), vitest, ruff (check and `format --check`), mypy, `tsc` | Same gates as toybox |

**Ports and how the app is reached.** `src/dnd/config.py` is the one owner of port numbers and
tunables; scripts and the Vite config read them from environment variables it documents
(`DND_PORT`, `DND_DEV_PORT`, `DND_LAN_IP`).

- **Play (home network):** FastAPI serves the built frontend (`frontend/dist`) and the API
  together on `--port 8420`, bound to the LAN address. This is the only LAN-reachable entry
  point, so the bind guard covers it. Child devices open `http://<host-lan-ip>:8420/child`.
- **Development:** the Vite dev server runs on `--port 4420`, bound to `127.0.0.1` only
  (`--strictPort`, never `host: true`), proxying `/api` and `/ws` to `127.0.0.1:8420`.

## 3. Data Store

All runtime data lives under `data/` (gitignored, never committed).

```
data/
  app.db                              # auth only (SQLite)
  models/silero_vad.onnx              # fetched once by scripts/fetch_models.py
  campaigns/
    <campaign_id>/
      campaign.json                   # name, created_at, story_so_far, session index
      characters/
        <character_id>.json           # name, description, avatar file, player label
        <character_id>.jpg            # approved avatar
      sessions/
        <session_id>/
          session.json                # name, options, status, started_at, ended_at
          events.jsonl                # append-only; the single source of truth
          transcript.jsonl            # one line per whisper utterance
          images/                     # generated pictures (pending, approved)
          summary.md                  # written at session end
```

**Identifiers (concrete formats):**

| Entity | Id format | Example |
|---|---|---|
| Campaign | slug of its name (`python-slugify`); empty slug becomes `campaign`; on collision append `-2`, `-3` | `adventure-1` |
| Session | `session-` + three-digit sequence within the campaign | `session-001` |
| Character | slug of the character name, unique within the campaign; empty slug becomes `character`. Typing a name whose slug already exists in the campaign reuses that saved character | `mr-black` |
| Seat (a player in one session) | `p` + number, in the order added (`p1` to `p8`) | `p1` |
| Event | `seq`: integer starting at 1, strictly increasing per session | `42` |
| Suggestion | `sug-` + the seq of its `suggestion_offered` event | `sug-57` |
| Action set | `act-` + the seq of its `action_set_shown` event | `act-61` |
| Image job (`job_id`) | `job-` + the seq of its `image_requested` event; generated by `ai/image_jobs.py` through the engine; used by `image_ready`, `image_failed`, `open_jobs` and the `{job_id}` route responses | `job-73` |
| Image | `img-` + first 12 hex characters of the stored file's SHA-256, `.jpg` | `img-3fa9c2d1b07e.jpg` |
| Device token | 32 random bytes, URL-safe base64; only its SHA-256 is stored | - |
| Pairing code | 4 digits, single use, expires after 5 minutes | `4821` |

Every id that arrives in a URL is validated against its format above (regular expressions defined
once in `storage/paths.py`), and every resolved path is checked to be inside `data/` before use.

**events.jsonl** - one JSON object per line: `{"seq", "ts" (UTC ISO 8601), "type", "data"}`.
Game state is a pure fold over the events (no clock, no I/O inside the fold); the server keeps it
in memory and can rebuild it from the file at any time. The event type list and the suggestion
kind list are each defined once (`game/events.py`) and imported by the writer, the fold, the
prompt builder, the validator and (through generated or hand-mirrored constants checked by a
test) the frontend. Tests assert identity (`is`), not equality.

Event types and their `data`:

| Type | `data` |
|---|---|
| `session_started` | `{}` |
| `player_added` | `{seat, label}` (label is the child's display label, for example "Child A") |
| `character_set` | `{seat, character_id, name}` |
| `avatar_approved` | `{seat, character_id, image_id}` |
| `scene_set` | `{title, detail}` |
| `activity_set` | `{title, detail}` |
| `npc_added`, `enemy_added` | `{name, detail}` |
| `npc_removed`, `enemy_removed` | `{name}` |
| `suggestion_offered` | `{suggestion: {kind, title, detail, choices?, seat?}}` |
| `suggestion_approved` | `{suggestion_id}` (the engine then appends the matching state event) |
| `action_set_shown` | `{prompt, choices: [str], for_seat?, quick?}` (2 to 4 choices; `for_seat` limits the buttons to one seat; `quick: true` marks a quick action, which does not end the turn) |
| `action_picked` | `{action_set_id, seat, choice_index}` (`seat` is `party` on a shared screen) |
| `action_resolved` | `{action_set_id, outcome}` |
| `image_requested` | `{job_id, purpose: "scene"\|"avatar", seat?, prompt}` |
| `image_ready` | `{job_id, image_id}` |
| `image_failed` | `{job_id, reason}` |
| `image_approved`, `image_rejected` | `{image_id}` |
| `encounter_started` | `{order: [{kind: "seat"\|"enemy", id}]}` (seat ids and enemy names, in turn order; added in Step 13) |
| `turn_advanced` | `{index}` (position in `order`; wraps to 0) |
| `encounter_ended` | `{}` |
| `shelf_image_shown` | `{shelf_id}` (a parent action, so it is its own approval; added in Step 14) |
| `steer_note` | `{text}` |
| `session_ended` | `{}` |

Suggestion kinds: `scene`, `activity`, `npc`, `enemy`, `action_set`, `character` (lobby only;
approving it sets the character name for `seat`).

**Game state (the fold's output):**

```json
{"status": "lobby|playing|ended", "version": 42,
 "players": [{"seat": "p1", "label": "Child A", "character_id": "mr-black",
              "name": "Mr. Black", "avatar_image_id": "img-..." }],
 "scene": {"title": "", "detail": ""}, "activity": {"title": "", "detail": ""},
 "npcs": [{"name": "", "detail": ""}], "enemies": [{"name": "", "detail": ""}],
 "main_image_id": null,
 "pending_images": [{"image_id": "", "purpose": "scene", "seat": null}],
 "action_set": {"id": "act-61", "prompt": "", "choices": [""],
                "picks": {"p1": 0}} ,
 "encounter": null,
 "steer_notes": [""], "open_jobs": ["job id"]}
```

A `suggestion_offered` event is appended when a suggestion is released to the parent page (dripped), not when its batch arrives, so its `ts` is the start of its 2 minutes; suggestions still waiting in the queue are not logged. Suggestions are not part of the fold's visible state; the suggester holds the visible queue in
memory. Expiry is decided at approval time by comparing the `suggestion_offered` event's `ts`
with now, so the fold stays pure.

**transcript.jsonl** - `{"ts", "text", "confidence"}` per utterance.

**`data/app.db` tables** (created idempotently at startup by `src/dnd/db.py`; no migration runner
in v0):

```sql
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auth_tokens (
  token_hash TEXT PRIMARY KEY, scope TEXT NOT NULL CHECK (scope IN ('parent','child')),
  campaign_id TEXT, session_id TEXT, seat TEXT,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT);
CREATE TABLE IF NOT EXISTS pairing_codes (
  code TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, session_id TEXT NOT NULL,
  seat TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT);
```

Toybox's `auth_tokens` and `settings` tables (its `db/migrations/0001_initial.sql`) are the
model; the builder reads that file and keeps the columns `core/auth.py` and `core/pin.py` need.
Toybox's `auth_tokens` columns are `token_hash, scope, child_session_label, created_at,
expires_at, last_used_at, revoked_at`; its `core/auth.py` selects `child_session_label` and
updates `last_used_at` (lines 131-198). The copy replaces `child_session_label` with
`campaign_id, session_id, seat` in its INSERT, SELECT and `TokenSubject`, and keeps
`last_used_at`. `core/pin.py` stores the hash in `settings` under the key `parent_pin_hash`.
Tokens last 24 hours (toybox `DEFAULT_TOKEN_TTL`); child tokens for a session are revoked when
that session ends.

**One writer per session.** All appends to `events.jsonl` go through `game/engine.py`, which
holds one `asyncio.Lock` per session and assigns `seq`. Code on other threads (audio) hands work
to the event loop with `loop.call_soon_threadsafe`. A test appends concurrently and checks `seq`
is gap-free and increasing.

**Only one session is open at a time** across all campaigns. Creating or reopening a session
while another is open is refused with a stable error; `GET /sessions/current` returns the open
one or 404.

**Duplicates and re-processing:** pictures are named by content hash, so an identical file is
stored once. Appending an event is the only write to game history. **Corruption protection:**
each append is one `write` of one line followed by flush; on load, a truncated last line is
skipped and reported; `session.json` and `campaign.json` are written to a temporary file and
renamed into place. **Restart recovery:** on load, an `image_requested` with no `image_ready` or
`image_failed` gets an `image_failed` (`reason: "restart"`); the in-memory suggestion queue
starts empty.

**Avatars use the same picture decisions.** An avatar request makes a pending picture with `purpose: "avatar"` and its `seat`. Approving it through the image approve route appends `image_approved` and then `avatar_approved`; "redo" is the image reject route followed by a new avatar request.

**Pictures:** the provider's output (about 1536x1024, 3 MB PNG) is checked by magic bytes,
downscaled with Pillow to at most 1280 px on the long side, and stored as JPEG (quality 85).
Avatars are stored at 512 px. Only the downscaled file is kept.

**Inputs the user provides:** an optional reference picture for an avatar (upload, at most 15 MB,
type checked by magic bytes, as toybox `storage/images.py` does).

## 4. Core Loop

**Setup.** Parent opens `/parent` on the host, sets a PIN on first run (PIN setup is accepted
only from the host itself), creates or picks a campaign, creates a session, and answers the setup
questions: whisper on or off; number of players; an optional adventure seed (setting, terrain, who lives there, difficulty, main creature); view mode (`per-child`: one device per child,
or `party`: one shared screen); picture interval (default 60 seconds).

**Pairing.** For each seat (or once for the party screen) the parent page shows a 4-digit code.
The child device opens `http://<host-lan-ip>:8420/child`, types the code, and receives a child
token bound to that seat (or to `party`). The child device never needs the parent PIN. Wrong
codes are rate limited and lock out after repeated failures.

**Lobby.** Parent adds players. If whisper heard who wants to be which character, the name is
offered as a `character` suggestion; otherwise the parent types it. Characters saved in the
campaign from earlier sessions are offered first. For each character an avatar is generated from
the name, or from a reference picture the parent uploads; the parent approves or asks for a
redo. Approved avatars and names appear on the child screens (avatar top left, name top middle).
Parent presses Start.

**Play.**
- Whisper transcribes continuously; the parent page shows the live transcript.
- The suggester runs once every `suggest_interval_s` (default 60 seconds; see Settings), and
  immediately after a steering note or the "suggest now" button. It skips a run when no new
  transcript, steering note or state change has arrived since its last call. It sends the game state, the story so far and the recent transcript to the text
  provider and gets back up to four suggestions.
- Suggestions appear on the parent page one every `drip_interval_s` (default 15 seconds); each
  disappears 2 minutes after it appeared (`SUGGESTION_TTL_S`). The parent can approve any visible
  one. Approving applies it to the game state.
- The parent can also set the scene, activity, NPCs and enemies by hand, and can type a steering
  note ("the tree is friendly after all") that the suggester must respect.
- About every 60 seconds (the session's picture interval), if the scene, activity or cast changed
  since the last picture, a scene picture is requested in the background. When ready it shows on
  the parent page as pending; the parent approves (it becomes the main picture on the child
  screens) or rejects (deleted). A "picture now" button requests one at once.
- Approving an `action_set` shows its 2 to 4 buttons over the lower middle of the child screen.
  One tap picks a button. Next to each button is a "?" button that reads that choice aloud
  (browser speech), as toybox does. Picks arrive on the parent page per seat; the parent resolves the action (chooses the
  outcome), which is logged and clears the buttons.

**Picture shelf.** Each campaign has a shelf of approved pictures with a short title each
(`data/campaigns/<campaign_id>/shelf/`). Every approved scene picture goes on it. During play the
parent can show any shelf picture on the child screens at once, with no wait; when the scene
changes, shelf pictures whose title matches the new scene are offered first. Before or during a
session the parent can pre-generate: type a list of places or moments ("forest", "castle gate",
"the haunted tree"), and each is made in the background and waits for approval onto the shelf.

**Microphone pause.** A large pause switch on the parent page stops listening at once (nothing is
transcribed or sent while paused) and shows a clear "not listening" mark; pressing it again
resumes. Toybox had this and it was useful.

**Turns (encounters).** The parent can start an encounter at any time during play: pick who
takes part (seats and enemies) and their order. While it runs, the parent page shows whose turn it
is, the child screens show a "Your turn" banner to that child and "<name>'s turn" to the others,
and a new action set is aimed at the current seat by default. Resolving a normal action advances
the turn; a quick action (a second, smaller choice in the same turn) does not. On an enemy's turn
the parent narrates and presses Next. "End encounter" returns to free play. The suggester is told
whose turn it is. There are no damage kinds, hit points or effects in v0; outcomes stay free text
(see section 9, Encounter depth).

**Settings.** The parent page has a settings panel, usable before and during play. Values are
stored in the `settings` table and apply at once. Each has a floor the page will not go below, so
the operator can slow things down by hand to save calls but not speed them past the floor.

| Setting | Default | Floor | Ceiling |
|---|---|---|---|
| `suggest_interval_s` (seconds between text calls) | 60 | 30 | 600 |
| `drip_interval_s` (seconds between suggestion cards) | 15 | 5 | 120 |
| `suggestions_per_call` | 4 | 1 | 6 |
| `suggestions_paused` | false | - | - |
| `picture_interval_s` (starts from the session option) | 60 | 30 | 900 |
| `pictures_paused` | false | - | - |
| `mic_paused` | false | - | - |
| `text_models` (provider and model per task, below) | see table | - | - |

Text tasks and their default models (each can be switched to any listed choice):

| Task | Default | Why | Other choices |
|---|---|---|---|
| `suggest` (play suggestions; lobby character names) | Claude Haiku | Runs most often; 8 s measured; cheapest on the subscription | Claude Sonnet, Codex (its small and its large model) |
| `summary` (once at session end; becomes the next session's memory) | Claude Sonnet | Quality matters more than speed; one call per session | Claude Opus, Claude Haiku, Codex large |

The list of selectable models is one table in `config.py` (provider, model id, label). The exact
Codex model ids are read from the installed CLI in Step 9, not guessed here. Pictures always go
through Codex.

**End.** Parent presses End session. The server writes `summary.md` (text provider), updates
`campaign.json` (`story_so_far`), saves characters, deletes pictures that were never approved,
revokes the session's child tokens and marks the session ended. Each sub-step can be run again
safely; `session_ended` is appended last; a second End is a no-op. The next session in the
campaign starts with that story, those characters and their avatars.

**Kid safety.** The players are young children: an early reader and a pre-reader. The suggester's system
prompt requires gentle, never frightening content; enemies are silly, not scary. Pictures follow this rule
unless the parent turns that picture rule off in Settings. The control,
however, is the approval gate: no AI text or picture reaches a child screen without a parent
approval event.

## 5. Modules

Backend package `src/dnd/`:

- `main.py`, `app.py`, `config.py`, `db.py` - entry point (`python -m dnd.main --host --port`),
  FastAPI app, lifespan wiring; ports and tunables; SQLite connect and table creation. `app.py`
  serves `frontend/dist` (single-page fallback for `/parent` and `/child`) when it exists.
  Startup refuses a non-loopback bind unless a parent PIN is set (bind guard).
- `core/` - copied from toybox with the prefix renamed: `errors.py`, `auth.py` (tokens, scopes
  `parent`, `child`), `pin.py`, `pin_rate_limit.py`, `bind_guard.py`, `pubsub.py`. New:
  `pairing.py` (pairing codes to child tokens bound to a seat or to `party`, rate limited).
- `ws/` - copied: `envelope.py`, `heartbeat.py`, `server.py`; new `topics.py` (must keep toybox's
  `Topic` string-enum interface that `envelope.py` and `pubsub.py` import). The Origin allow-list
  is built from `config.py` (loopback, plus `http://<DND_LAN_IP>:<DND_PORT>`), not hardcoded.
- `storage/` - `paths.py` (folder layout, id patterns, inside-`data/` check), `campaigns.py`,
  `sessions.py`, `eventlog.py`, `images.py` (only these toybox primitives: magic-byte check,
  hash naming, staging then atomic rename; toybox's database lookup is not copied; adds
  downscaling).
- `game/` - `events.py` (event types and suggestion kinds), `state.py` (the fold), `engine.py`
  (the single writer: validate, append, publish), `views.py` (parent view and the filtered child
  view).
- `audio/` - copied: `capture.py`, `ring_buffer.py`, `vad.py`, `stt.py`, `devices.py` (drop the
  `..metrics` import); rewritten `pipeline.py` (utterance to `transcript.jsonl`, publish, rolling
  buffer; none of toybox's listening modes, mic state, database or trigger registry).
- `ai/` - `providers.py` (`TextProvider`, `ImageProvider` protocols and fakes), `proc.py`
  (run a command-line tool with stdin prompt, timeout and whole-process-tree kill),
  `claude_cli.py`, `codex_cli.py`, `suggester.py` (batch call, drip queue, expiry),
  `prompts.py`, `image_jobs.py` (background queue, two at a time), `summarizer.py`.
- `api/` - `auth.py` (a rewrite: toybox's routes differ), `auth_dep.py` (copied), `campaigns.py`,
  `sessions.py`, `players.py`, `play.py`, `images.py`, `child.py`, `files.py` (the gated picture
  route; not a plain static mount, because it checks approval state for child tokens).

Frontend `frontend/src/`:

- `parent/` - `App.tsx`, `ws.ts` (copied), `pages/{Setup,Lobby,Play,Ended}.tsx`,
  `components/{PinSetup,PinLogin}.tsx` (copied), `components/{PairingCodes,PlayerCard,
  AvatarApproval,StatePanel,SuggestionStrip,ApprovalCard,PendingPictures,ActionSetEditor,
  PicksPanel,SteerBox,TranscriptPane,Notices}.tsx`.
- `child/` - `App.tsx`, `ws.ts`, `wakeLock.ts`, `tts.ts` (copied),
  `components/{PairScreen,SeatHeader,PartyHeader,MainPicture,ActionButtons}.tsx`
  (`ActionButtons` from toybox `ChoiceButton`).
- `shared/` - `api.ts`, `types.ts` (hand-written in v0; a test compares the event-type and
  suggestion-kind lists with the backend's).

## 6. API Route Contract

All routes are under `/api`. `P` = parent token, `C` = child token. Errors use
`{"error": {"code": "<stable_code>", "message": "..."}}`. State-changing play routes return
`{"version": <last event seq>}`.

| Method | Path | Auth | Body | Returns |
|---|---|---|---|---|
| GET | `/auth/status` | none | - | `{pin_set: bool}` |
| POST | `/auth/pin/setup` | none; loopback clients only; refused once a PIN exists | `{pin}` | `{token}` |
| POST | `/auth/pin/login` | none (rate limited) | `{pin}` | `{token}` |
| POST | `/auth/pairing-codes` | P | `{seat}` (`p1`..`p8` or `party`) for the open session | `{code, expires_at}` |
| POST | `/auth/pair` | none (rate limited, lockout) | `{code}` | `{token, seat}` |
| GET | `/campaigns` | P | - | `[{id, name, sessions: n}]` |
| POST | `/campaigns` | P | `{name}` | `{id, name}` |
| GET | `/campaigns/{cid}` | P | - | `{id, name, story_so_far, characters: [{character_id, name, avatar_url}], sessions: [{id, name, status}]}` |
| POST | `/campaigns/{cid}/sessions` | P | `{name, options}` | `{id}` |
| GET | `/sessions/current` | P | - | parent view (below, plus `paired_seats`) or 404 |
| POST | `/sessions/{sid}/players` | P | `{label, character_name?}` | `{seat, version}` |
| POST | `/sessions/{sid}/players/{seat}/character` | P | `{character_name}` | `{version}` |
| POST | `/sessions/{sid}/players/{seat}/avatar` | P | multipart: optional `reference` file | `{job_id, version}` |
| POST | `/sessions/{sid}/start`, `/end` | P | - | `{version}` |
| POST | `/sessions/{sid}/state` | P | `{op: "set_scene"\|"set_activity"\|"add_npc"\|"remove_npc"\|"add_enemy"\|"remove_enemy", title?, name?, detail?}` | `{version}` |
| POST | `/sessions/{sid}/steer` | P | `{text}` | `{version}` |
| POST | `/sessions/{sid}/suggestions/{id}/approve` | P | - | `{version}`; 410 `suggestion_expired` if past its time |
| POST | `/sessions/{sid}/action-sets` | P | `{prompt, choices, for_seat?}` | `{id, version}` |
| POST | `/sessions/{sid}/action-sets/{id}/resolve` | P | `{outcome}` | `{version}` |
| POST | `/sessions/{sid}/images/request` | P | - | `{job_id, version}` |
| POST | `/sessions/{sid}/images/{id}/approve`, `/reject` | P | - | `{version}` |
| GET | `/settings` | P | - | `{values: {...}, limits: {key: {min, max, default}}, text_model_choices: [{provider, model, label}]}` |
| PUT | `/settings` | P | any subset of the settings keys | `{values}`; 422 `out_of_range` below a floor or above a ceiling |
| POST | `/sessions/{sid}/suggest-now` | P | - | `{version}` |
| GET | `/campaigns/{cid}/shelf` | P | - | `[{shelf_id, title, url, created_at}]` |
| POST | `/campaigns/{cid}/shelf/pregenerate` | P | `{titles: [str]}` (1 to 12) | `{job_ids}` |
| POST | `/campaigns/{cid}/shelf/{shelf_id}/approve`, `/reject` | P | - | `{ok}` |
| POST | `/sessions/{sid}/shelf/{shelf_id}/show` | P | - | `{version}` |
| POST | `/sessions/{sid}/encounter` | P | `{op: "start", order: [{kind, id}]}` \| `{op: "next"}` \| `{op: "end"}` | `{version}` |
| GET | `/child/view` | C | - | child view (below) |
| POST | `/child/pick` | C | `{action_set_id, choice_index}` | `{version}` |
| GET | `/files/{cid}/{sid}/{image_id}` and `/files/{cid}/characters/{character_id}` | P; C only for approved pictures of its own session | - | the picture; 403 `not_approved` otherwise |

`options`: `{whisper: bool, players: int (1-8), view_mode: "per-child"|"party",
picture_interval_s: int (default 60), seed?: {setting?, terrain?, inhabitants?, difficulty?: "gentle"|"medium"|"tricky", creature?}}`.
The optional `seed` is the "dungeon maker": free-text setting (castle, mountain), terrain (regular, irregular), who lives there (locals, visitors, both), a difficulty level and a main creature. It is stored in `session.json`, shown on the Play page, and given to the suggester in every prompt.

**Parent view:** `{campaign: {id, name}, session: {id, name, options}, state: <game state of
section 3>, suggestions: [{id, kind, title, detail, choices?, seat?, expires_at}],
story_so_far, saved_characters: [{character_id, name, avatar_url}]}`.

**Child view** (built only from approval events): `{status, version, view_mode,
me: {seat, name, avatar_url} | null, party: [{seat, name, avatar_url}],
scene_title, main_image_url | null, action_set: {id, prompt, choices, my_pick, quick} | null,
turn: {current_name, mine: bool} | null}`.
In `per-child` mode `party` is empty; on the party screen `me` is null.

**Token transport (built in Step 2).** The token travels only in the `X-Dnd-Token` request header (one constant in the backend, mirrored in `frontend/src/shared/api.ts` and checked by a drift test); a token in the URL is ignored. Because an `<img src>` cannot send a header, every picture on the parent and child pages is fetched through the shared request wrapper and shown from an object URL (fetch-to-blob), never by a plain image address.

**Host allow-list (built in Step 2).** A middleware (`api/host_guard.py`) refuses, with 400 `host_not_allowed`, any request whose `Host` is not: a loopback name or address with the server port or the dev port; `<DND_LAN_IP>:<DND_PORT>`; or the bind address itself when it is a specific IP. `allowed_hosts()` is the one helper; origins are derived from it as `http://` + each allowed host.

WebSocket `/ws` (toybox protocol: first message `{"type":"auth","token"}`, then `subscribe`;
envelope `{topic, ts, payload, schema_version}`):

| Topic | Who | Payload |
|---|---|---|
| `session.state` | parent, child | `{version}` (re-fetch your view) |
| `transcript` | parent | `{ts, text, confidence}` |
| `suggestions` | parent | `{visible: [suggestion as in the parent view]}` |
| `images.pending` | parent | `{pending: [{image_id, purpose, seat}]}` |
| `picks` | parent | `{action_set_id, picks: {seat: choice_index}}` |
| `notices` | parent | `{level: "info"\|"warn", source: "text"\|"image"\|"mic"\|"pairing", message}` |

**Picture pipeline facts (built in Step 6).** `POST /sessions/{sid}/images/request` answers 202 at once and the job runs in the background, two at a time; at most 24 jobs may be open and one more is refused with 409 `image_queue_full`. Each job gets a folder `job-<seq>-<8 hex>` under `<data dir>/image-jobs` (`DND_WORK_DIR` overrides) holding a marker file `.dnd-image-job` and an empty `run` folder the tool runs in; startup cleanup removes only folders with that name and a matching marker, so nothing else may be kept there. `image_failed` reasons include `timeout`, `tool_missing`, `tool_failed`, `no_picture`, `cancelled`, `restart`, `duplicate` and `rejected`. The fold keeps internal `jobs`, `approved_images` and `rejected_images` (not sent to clients); a rejected or duplicate picture is never stored twice and an approved file is never deleted by a reject. `GET /files/...` serves a child token only the approved main picture of its own session while its seat still fits the session. `DND_IMAGE_PROVIDER=fake` selects a no-tool picture maker for development and tests. Picture requests are currently allowed only while the session is playing (`require_playing`). Measured on the host: 52 s from request to ready, stored 1280x853 JPEG of about 280 KB; the operator's own Codex hooks run inside each job.

**WebSocket protocol facts (built in Step 3).** After the handshake the client has 5 seconds to send the auth message; the server answers `ready`; a subscription starts empty and `subscribe` adds topics the scope allows (`rejected` otherwise); a malformed message after auth gets `bad_message`. Close codes: 1008 means the token was refused, revoked or expired, or the session ended, and is final (the shared client `frontend/src/shared/wsClient.ts` stops reconnecting and calls `clearToken` and `onAuthRefused`); 1009 means a message over 4,096 characters (frames are capped at 16 KiB by the server); 1013 means a connection cap was reached (16 not-yet-signed-in sockets and 64 total, at most 4 not-yet-signed-in per device, with 4 and 8 reserved for the host computer). The token on an open socket is re-checked on every heartbeat. Code that publishes from a worker thread must use the hub's `publish_threadsafe`; `publish` runs on the event loop only. Pairing: 20 wrong codes across all devices cancel every live code (`409 pair_codes_cancelled`, a `notices` message with `source: "pairing"`) until the parent issues a new one.

## 7. Project Structure

```
dollhouses-and-dragons/
  plan.md
  AGENTS.md  CLAUDE.md  README.md  LICENSE  .gitignore  .python-version
  pyproject.toml  uv.lock
  src/dnd/            # backend (section 5)
  frontend/           # Vite app: src/parent, src/child, src/shared
  tests/              # pytest: unit, api, integration (fake providers)
  scripts/
    launch.ps1        # build the frontend, start the server on the LAN address
    fetch_models.py   # one-time download of the Silero VAD model
    smoke_real.py     # one real cycle through the real providers
    replay_transcript.py  # feed a text file as if whisper heard it
  docs/               # proposal page, review findings, run notes
  data/               # runtime, gitignored
```

## 8. Key Design Decisions

- **Start fresh and copy modules from toybox; do not fork.** A survey on 2026-12-29 found the
  reusable core (auth, WebSocket, audio, image storage, a few frontend pieces) is about 5 to 6
  thousand well-tested lines, while most of toybox's 41 thousand backend lines are templates,
  toys, rewards and flags this project would only delete.
- **AI through the signed-in command-line tools, not provider web APIs.** The operator has
  subscriptions, not API keys. Toybox learned that calling a provider's web API with a
  subscription token gets rate-limited to nothing. Both tools were proven with real calls on
  2026-12-29. Each sits behind a small interface so an API-key provider can be added later.
- **The command-line tools are agents, so they are boxed in.** Room speech and typed names flow
  into prompts. Prompts go in on standard input, never as command arguments (`codex` is a `.cmd`
  shim, so arguments pass through `cmd.exe` parsing). Claude runs with `--tools ""`,
  `--strict-mcp-config`, `--no-session-persistence`, `--setting-sources project` and an empty
  temporary working folder, so it has no tools and the operator's own hooks do not run inside
  it. `--bare` is never used: it disables subscription sign-in. Codex runs in a fresh empty
  folder per job with `--ephemeral` and `--sandbox workspace-write`. Model output is data: it is
  parsed and validated, never executed. On timeout the whole process tree is killed.
- **Events file as the single source of truth, with one writer.** Game state is a fold over
  `events.jsonl`; all appends go through one locked writer per session.
- **Parent approval is the only path to a child screen.** The child view is built only from
  approval events, and the picture route refuses a child token for any picture that is not
  approved. Both are tested.
- **Proper pairing from day one.** Child devices get their own token from a short code, rate
  limited. Toybox left this unfinished (its kiosk logs in with the parent PIN).
- **One LAN entry point, guarded at startup.** For play, FastAPI serves the built frontend and
  the API on one port. The server refuses a non-loopback bind unless a parent PIN is set, and
  PIN setup is accepted only from the host itself. The Vite dev server never listens on the LAN.
- **Slow pictures are designed around, not waited on.** A picture takes about 45 seconds, so
  pictures are background jobs (two at a time) that arrive as pending approvals. The picture
  timer skips when nothing changed.
- **Suggestions are batched, then dripped, and the pace is the operator's.** One text call
  returns up to four suggestions; by default there is one call a minute and one card every 15
  seconds, each gone after 2 minutes. A settings panel lets the operator slow or pause this
  during play; floors stop it going faster than the defaults' lower bounds. A call is skipped
  when nothing new has happened.
- **Text models are chosen per task.** Both the Claude and the Codex command-line tools can
  serve text; the cheap fast model does the frequent suggestions and a stronger one writes the
  end-of-session summary. Pictures always go through Codex.
- **Two children, two picks: the parent decides.** No automatic vote in v0.
- **Pre-reader friendly buttons.** Large buttons; one tap picks; a "?" button beside each one
  reads it aloud (the toybox pattern, `ChoiceReadButton`).
- **Privacy.** `data/` is never committed. Code, tests, docs and fixtures use "Child A" and
  "Child B"; the sample transcript is synthetic. The repository is private until after the first
  play session and a name check. Note for the README: during play, transcribed room speech
  (which can include names said aloud) is sent to Claude, and scene descriptions are sent to
  OpenAI, under the operator's own accounts.

## 9. Open Questions / Risks

| Item | Risk | Mitigation |
|---|---|---|
| Picture speed (about 45 s) | Pictures lag the story | Background jobs, approval queue, "picture now" button; a faster provider can be added behind `ImageProvider` |
| Named characters from games or shows | The image tool may refuse or alter them | Describe the look in words; let the parent upload a reference picture; redo button |
| Whisper and children's voices | Small children are transcribed poorly | Parent can type everything; suggestions work from whatever was heard plus steering notes |
| Subscription limits | Many calls in one session could hit a usage limit | Both timers skip when nothing changed; one text call a minute by default, slower or paused from the settings panel; providers fail soft (a notice, play continues by hand) |
| CLI behavior changes | `codex exec` or `claude -p` flags or output change | Adapters are small; `scripts/smoke_real.py` detects it in one run |
| Structured output flags | `claude --output-format json --json-schema` and `codex exec --output-schema` exist in help but are untried here | Steps 6 and 9 try them in their real-call evidence; fallback is to extract and validate JSON from plain text |
| `codex exec -i <FILE>` for reference pictures | Listed in help but untried with the image tool | Step 7 tries it; fallback is a text description |
| Codex leaves a copy of each picture under `%USERPROFILE%\.codex\generated_images\` | Private pictures accumulate outside `data/` | The adapter deletes only a file it can attribute to its own job from that job's output; otherwise it leaves it and the README says where to clear them |
| First-run downloads | The Silero VAD model and the whisper model need the network once; CUDA needs the cuBLAS/cuDNN runtime | `scripts/fetch_models.py`; whisper falls back to CPU; the README lists this |
| Windows Firewall | Child devices cannot reach port 8420 until Windows allows it | The first LAN start prompts the operator; M1 checks a second device connects |
| Encounter depth (after first play) | v0 has turns and quick actions (Step 13) but not the rest of the friend's ideas: damage kinds such as slash or fireball, creature reactions, and effects that stick | The first phase after M2 adds a damage kind on a choice, and reaction and effects as events on enemies and players, once a real session shows what suits the children |
| Deferred after v0 | Web-search avatars; picture icons on buttons; stopping-point detection; a storybook page at session end (operator: much later); a fuller steering terminal; enemy health or turns; generated frontend types | Decide after the first play session |

## 10. How to Run

First time:

```powershell
cd <repo>
uv sync
uv run python scripts/fetch_models.py
```

```powershell
cd <repo>\frontend
npm install
```

Play on the home network (builds the frontend, then serves everything on port 8420; set the PIN
once at `http://localhost:8420/parent` on the host before the first LAN start):

```powershell
cd <repo>
powershell -File scripts\launch.ps1
```

Then open `http://localhost:8420/parent` on the host and `http://<host-lan-ip>:8420/child` on each
child device. Stop with Ctrl+C in that window. Forgotten PIN: stop the server and delete the
`parent_pin_hash` row of the `settings` table (or the whole `data/app.db`; game folders are not affected), then set a new one.

Local development (two terminals):

```powershell
uv run python -m dnd.main --host 127.0.0.1 --port 8420
```

```powershell
npm run dev -- --host 127.0.0.1 --port 4420 --strictPort
```

Checks:

```powershell
uv run pytest
uv run ruff check .
uv run ruff format --check src tests scripts
uv run mypy src
```

```powershell
npm run test -- --run
npm run typecheck
npm run build
```

Requirements: Windows 11, Python 3.12, Node 20 or later, the `claude` and `codex` command-line
tools installed and signed in on the host, a microphone. An NVIDIA graphics card is optional.

## 11. Development Process

Built with `/build-phase`, one `/build-step` per step, each in a worktree. Steps that create a
security or data boundary use `--reviewers deep` (Steps 1, 2, 3, 4 and 6); the rest use
`--reviewers code`. Browser-based reviewers are not used: the parent page sits behind a PIN.
The frontend has no linter in v0; `tsc` (typecheck) and vitest are its gates. Tests use fake providers and `DND_DISABLE_AUDIO=1`; real providers are exercised only where a
step's Done-when says so, by `scripts/smoke_real.py`, and in the manual steps. Each step that
adds a component must include a test that reaches it through the production entry point (the
FastAPI app), not only a unit test. Before copying a toybox file, read it and its imports; the
Appendix lists known transitive dependencies.

## Build Steps

### Automated Steps
(These run unattended via /build-phase.)

### Step 1: Project skeleton and campaign/session storage
- **Problem:** Create the uv project (Python pinned to 3.12), FastAPI app, `config.py`, and Vite app skeleton with `/parent` and `/child` routes. Implement the folder layout and id rules of section 3, the event types and suggestion kinds, the append-only event log with truncated-line handling, the single locked writer, the pure state fold, restart recovery, the one-open-session rule, and parent routes to create and read campaigns and sessions (auth dependency stubbed until Step 2).
- **Type:** code
- **Status:** DONE (2026-12-29)
- **Issue:** #1
- **Flags:** --reviewers deep --isolation worktree
- **Produces:** the project skeleton, storage and game core, campaign and session routes, tests.
- **Files:** `pyproject.toml`, `.python-version`, `src/dnd/main.py`, `src/dnd/app.py`, `src/dnd/config.py`, `src/dnd/storage/paths.py`, `src/dnd/storage/campaigns.py`, `src/dnd/storage/sessions.py`, `src/dnd/storage/eventlog.py`, `src/dnd/game/events.py`, `src/dnd/game/state.py`, `src/dnd/game/engine.py`, `src/dnd/api/campaigns.py`, `src/dnd/api/sessions.py`, `frontend/package.json`, `frontend/vite.config.ts`, `frontend/src/parent/App.tsx`, `frontend/src/child/App.tsx`, `frontend/src/shared/types.ts`, `tests/test_storage.py`, `tests/test_state.py`, `tests/test_api_campaigns.py`
- **Done when:** pytest passes, including: creating campaign "Adventure 1" then a session yields `data/campaigns/adventure-1/sessions/session-001/` with `session.json` and `events.jsonl`; rebuilding state from the file equals the in-memory state; a truncated last line is skipped; 50 concurrent appends give gap-free increasing `seq`; an id that fails its pattern or a path outside `data/` is refused; a name that slugifies to empty gets the fallback id; a second open session is refused; an `image_requested` with no result becomes `image_failed` on load. ruff, ruff format check and mypy are clean; `npm run build` and `npm run typecheck` succeed.
- **Depends on:** none

### Step 2: PIN, bind guard, tokens and serving the built frontend
- **Problem:** Add `db.py` with the section 3 tables. `src/dnd/core/errors.py` already exists from Step 1 and owns the `AppError` classes: merge what toybox's `core/errors.py` adds into it, never overwrite it. Replace the Step 1 auth stub (`api/auth_stub.py`) with the real dependency and delete the stub. Also fold in three small Step 1 review notes: retry `read_session` when Windows briefly refuses a read during an atomic replace (a poll of `/sessions/current` must not return a one-off 500); put a `max_length` on request `name` fields; and remove the unused `ensure_inside` in `storage/paths.py` (or make `resolve_inside` its only implementation). Copy toybox `auth.py`, `pin.py`, `pin_rate_limit.py`, `bind_guard.py` and `api/auth_dep.py` with the prefix renamed and their database access pointed at `db.py`. Write `api/auth.py` for `/auth/status`, `/auth/pin/setup` (loopback clients only, refused once set) and `/auth/pin/login`. Protect every existing route with the parent token. Make `app.py` serve `frontend/dist` with a single-page fallback. Add the parent PIN setup and login screens.
- **Type:** code
- **Status:** DONE (2026-12-29)
- **Issue:** #2
- **Flags:** --reviewers deep --isolation worktree
- **Produces:** parent sign-in end to end; a guarded LAN entry point.
- **Files:** `src/dnd/db.py`, `src/dnd/core/errors.py`, `src/dnd/core/auth.py`, `src/dnd/core/pin.py`, `src/dnd/core/pin_rate_limit.py`, `src/dnd/core/bind_guard.py`, `src/dnd/api/auth.py`, `src/dnd/api/auth_dep.py`, `src/dnd/api/host_guard.py`, `src/dnd/app.py`, `src/dnd/main.py`, `frontend/src/parent/components/PinSetup.tsx`, `frontend/src/parent/components/PinLogin.tsx`, `frontend/src/shared/api.ts`, `tests/test_auth.py`, `tests/test_bind_guard.py`
- **Done when:** pytest and vitest pass, including: starting with a non-loopback host and no PIN exits with a stable error code; `/auth/pin/setup` from a non-loopback client address is refused, and is refused from anywhere once a PIN exists; repeated wrong PINs are rate limited; campaign routes return 401 without a parent token; with a built `frontend/dist`, `GET /parent` and `GET /child` return the app page from the FastAPI app.
- **Depends on:** 1

### Step 3: Pairing and WebSocket
- **Problem:** Add pairing codes (4 digits, single use, 5 minutes, rate limited with lockout) that yield child tokens bound to the open session and a seat or `party`. Copy toybox `core/pubsub.py`, `ws/envelope.py`, `ws/heartbeat.py`, `ws/server.py`; write `ws/topics.py` with the section 6 topics and per-scope permissions; build the Origin allow-list from Step 2's `allowed_hosts()` helper (`http://` + each allowed host, so the loopback dev origin on port 4420 is admitted and the Vite `/ws` proxy works in development), never a second hand-kept list. Re-probe the Host guard with a real WebSocket handshake (Step 2 could not: no WebSocket route existed). Also fold in four small Step 2 review notes: use one shared loopback-name set for `host_guard.py` and `bind_guard.py`; name the variable in the error when `DND_PORT` or `DND_DEV_PORT` is not a number and range-check `--port`; remove the unused `pin_is_set` re-export in `bind_guard.py`; correct `Engine.open_session`'s docstring (it is for startup recovery only). Copy the frontend `ws.ts` clients.
- **Type:** code
- **Status:** DONE (2026-12-29)
- **Issue:** #3
- **Flags:** --reviewers deep --isolation worktree
- **Produces:** child devices can pair and both sides get live change signals.
- **Files:** `src/dnd/core/pairing.py`, `src/dnd/core/pubsub.py`, `src/dnd/ws/envelope.py`, `src/dnd/ws/heartbeat.py`, `src/dnd/ws/server.py`, `src/dnd/ws/topics.py`, `src/dnd/api/auth.py`, `frontend/src/parent/ws.ts`, `frontend/src/child/ws.ts`, `tests/test_pairing.py`, `tests/test_ws.py`
- **Done when:** pytest and vitest pass, including: a pairing code works once and not after 5 minutes; repeated bad codes lock the client out; a child token cannot call a parent route or subscribe to a parent topic; a WebSocket with an Origin outside the allow-list is refused, one from `http://<DND_LAN_IP>:<DND_PORT>` is accepted and one from the loopback dev origin (`http://127.0.0.1:4420`) is accepted; a WebSocket handshake with a disallowed Host is refused; an integration test connects a parent and a child WebSocket through the app and both receive a `session.state` signal after an event is appended.
- **Depends on:** 2

### Step 4: Setup, lobby and the child screen shell
- **Problem:** Fold in the Step 3 review notes first: wire the shared WebSocket client's `onAuthRefused` and `clearToken` on both pages (parent: back to PIN login; child: back to the pairing screen); make `POST /api/auth/pairing-codes` refuse a seat that has no player in the open session (`party` only when the session's view mode is `party`); cap signed-in sockets per token (4) so one token cannot fill the total cap; remove or test the unreachable post-auth disconnect handler in `ws/server.py`; and give `WS_MAX_SIZE_BYTES` real headroom over the 4,096-character cap or correct its comment. Build the parent pages for campaign and session setup (with the setup questions, including the optional adventure seed) and the lobby (add players, type or pick character names, show pairing codes, Start). Build `game/views.py` (parent view and the approval-only child view), the players and child routes, the child pairing screen, and the child view with avatar placeholder (initials), name top middle and empty main area; and the party view showing every seat.
- **Type:** code
- **Status:** DONE (2026-12-29)
- **Issue:** #4
- **Flags:** --reviewers deep --isolation worktree
- **Produces:** players added on the parent page appear by name on paired child screens.
- **Files:** `src/dnd/api/players.py`, `src/dnd/api/child.py`, `src/dnd/api/auth.py`, `src/dnd/ws/server.py`, `src/dnd/api/sessions.py`, `src/dnd/game/views.py`, `src/dnd/game/engine.py`, `frontend/src/parent/pages/Setup.tsx`, `frontend/src/parent/pages/Lobby.tsx`, `frontend/src/parent/components/PairingCodes.tsx`, `frontend/src/parent/components/PlayerCard.tsx`, `frontend/src/parent/App.tsx`, `frontend/src/child/App.tsx`, `frontend/src/child/components/PairScreen.tsx`, `frontend/src/child/components/SeatHeader.tsx`, `frontend/src/child/components/PartyHeader.tsx`, `tests/test_lobby.py`, `tests/test_child_view.py`
- **Done when:** pytest and vitest pass, including an integration test through the app: add two players, pair two child tokens, `GET /api/child/view` for each returns only that seat in `me`; the party token's view returns both in `party`; typing a character name whose slug is saved in the campaign reuses that character; pressing Start appends `session_started`; a test proves the child view contains no field sourced from a non-approval event.
- **Depends on:** 3

### Step 5: Play loop by hand
- **Problem:** Fold in the Step 4 review notes first: make the shared WebSocket client call its refresh callback on the first accepted auth as well as on reconnects, so a change landing between a page's first fetch and its socket becoming ready is not missed; strip control characters and bidirectional-override characters from player labels and character names; make the child-view leak test also run with an empty scene so a fallback such as `scene.title or activity.title` cannot hide; when a typed name maps to a reserved-device slug (for example "Nul"), do not reuse an unrelated saved character that happens to hold the suffixed id; and drive the two reconnect tests with fake timers. Then build the parent Play page: state panel (showing the adventure seed) to set scene and activity and to add or remove NPCs and enemies; action set editor (for everyone or for one seat); picks panel; resolve. Build the child action buttons (large; one tap picks; a "?" button beside each reads it aloud, after toybox's `ChoiceReadButton`; copy toybox `tts.ts` and `wakeLock.ts`) and show the scene title in the main area until a picture exists.
- **Type:** code
- **Status:** DONE (2026-12-29)
- **Issue:** #5
- **Flags:** --reviewers code --isolation worktree
- **Produces:** a session playable by typing: scene, cast, action buttons, picks, outcomes.
- **Files:** `src/dnd/api/play.py`, `src/dnd/game/engine.py`, `frontend/src/parent/pages/Play.tsx`, `frontend/src/parent/components/StatePanel.tsx`, `frontend/src/parent/components/ActionSetEditor.tsx`, `frontend/src/parent/components/PicksPanel.tsx`, `frontend/src/child/components/ActionButtons.tsx`, `frontend/src/child/tts.ts`, `frontend/src/child/wakeLock.ts`, `tests/test_play.py`
- **Done when:** pytest and vitest pass, including a full round trip through the app: parent shows an action set, each child token sees it, each picks, the parent view lists both picks by seat, resolve clears the buttons from both child views, and every action is in `events.jsonl`; an action set with `for_seat` appears only in that seat's child view (and on the party screen); a vitest test shows one tap on a choice picks it without speaking, and a tap on its "?" button speaks it and does not pick.
- **Depends on:** 4

### Step 6: Picture provider, job queue and the approval gate
- **Problem:** Add `ai/proc.py` (run a tool with the prompt on stdin, timeout, whole-process-tree kill on Windows), the `ImageProvider` interface with a fake, and the Codex adapter (`codex.cmd exec --skip-git-repo-check --ephemeral --sandbox workspace-write -C <fresh empty dir> -` with the prompt on stdin, timeout 120 s). Add the background job queue (two at a time), "picture now", magic-byte check and downscale to JPEG, pending-picture approve and reject, the gated `/files` route, and the child main picture. Publish `images.pending` and `notices`.
- **Type:** code
- **Status:** DONE (2026-12-29)
- **Issue:** #6
- **Flags:** --reviewers deep --isolation worktree
- **Produces:** the parent can request a scene picture, approve it, and the children see it.
- **Files:** `src/dnd/ai/proc.py`, `src/dnd/ai/providers.py`, `src/dnd/ai/codex_cli.py`, `src/dnd/ai/image_jobs.py`, `src/dnd/ai/prompts.py`, `src/dnd/storage/images.py`, `src/dnd/api/images.py`, `src/dnd/api/files.py`, `frontend/src/parent/components/PendingPictures.tsx`, `frontend/src/parent/components/Notices.tsx`, `frontend/src/child/components/MainPicture.tsx`, `tests/test_proc.py`, `tests/test_image_jobs.py`, `tests/test_files_gate.py`
- **Done when:** pytest and vitest pass with the fake provider, including: a pending picture is absent from the child view and `/files/...` returns 403 `not_approved` to a child token until approved, then 200; reject deletes the file; a provider failure or timeout appends `image_failed`, publishes a notice and does not crash; a test starts a process that spawns a child process, times it out, and proves both are gone; the stored file is a JPEG at most 1280 px on its long side. Separately, the step's saved evidence shows one real picture made by the adapter (command, seconds, stored size) and what happened to the copy under `.codex\generated_images`.
- **Depends on:** 5

### Step 7: Avatars and the scene picture timer
- **Problem:** Fold in the Step 6 review notes first: allow avatar picture requests in the lobby (Step 6 allows picture requests only while playing); copy an uploaded reference file into the job's `run` folder before passing it to the tool with `-i`; make the picture timer skip while a scene picture job is already open, so it cannot fill the queue behind a backlog; delete a stored picture file that restart recovery closed without an event referencing it; remove the marker file last in startup cleanup and write it before anything else when a job folder is made; pin the candidate cap in `find_generated_paths` with a test; and define each failure reason once (the text table in `image_jobs.py` repeats literals `providers.py` already defines). Then add avatar requests per seat from the character name or an uploaded reference picture (at most 15 MB; try `codex exec -i <FILE>`, fall back to a text description), with approve or redo on the parent page and the approved avatar shown on child screens and saved for the character. Add the scene picture timer (the `picture_interval_s` setting, which starts from the session option and has a floor of 30 s, and the `pictures_paused` setting; skips when scene, activity and cast are unchanged since the last request).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #7
- **Flags:** --reviewers code --isolation worktree
- **Produces:** approved avatars on child screens; scene pictures that arrive on their own.
- **Files:** `src/dnd/api/players.py`, `src/dnd/ai/image_jobs.py`, `src/dnd/ai/prompts.py`, `src/dnd/game/engine.py`, `frontend/src/parent/components/AvatarApproval.tsx`, `frontend/src/parent/components/PlayerCard.tsx`, `frontend/src/child/components/SeatHeader.tsx`, `tests/test_avatars.py`, `tests/test_picture_timer.py`
- **Done when:** pytest and vitest pass with the fake provider and a fake clock, including: an avatar appears in the child view only after `avatar_approved`; redo replaces the pending avatar; an upload over 15 MB or of a non-image type is refused; the timer requests after a scene change and does not request while state is unchanged. Separately, the saved evidence shows one real avatar with and one without a reference picture (or the recorded reason the reference path fell back).
- **Depends on:** 6

### Step 8: Whisper transcript
- **Problem:** Copy the toybox audio modules (`capture`, `ring_buffer`, `vad`, `stt`, `devices`; remove the metrics import). Write the pipeline: each utterance is appended to `transcript.jsonl`, published on `transcript`, and kept in a rolling buffer. Honor the session's whisper option and `DND_DISABLE_AUDIO=1`. Add `scripts/fetch_models.py` for the Silero VAD model. Add the microphone pause: a `mic_paused` setting that stops capture and transcription at once, a large pause switch on the parent page with a clear "not listening" mark, and a `PUT` route for it if the settings routes of Step 9 do not exist yet (Step 9 then folds it into the settings store). Show the live transcript on the parent page; report microphone and model problems on `notices`.
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #8
- **Flags:** --reviewers code --isolation worktree
- **Produces:** live transcript on the parent page during a session.
- **Files:** `src/dnd/audio/capture.py`, `src/dnd/audio/ring_buffer.py`, `src/dnd/audio/vad.py`, `src/dnd/audio/stt.py`, `src/dnd/audio/devices.py`, `src/dnd/audio/pipeline.py`, `src/dnd/app.py`, `scripts/fetch_models.py`, `frontend/src/parent/components/TranscriptPane.tsx`, `frontend/src/parent/components/MicPause.tsx`, `tests/test_audio_pipeline.py`
- **Done when:** pytest and vitest pass, including an integration test that injects audio segments through the pipeline with a stub recognizer and sees lines in `transcript.jsonl` and on the parent WebSocket; while paused, injected audio produces no transcript line and no WebSocket message, and resuming restores both; the app starts cleanly with audio disabled, with whisper switched off, and with the VAD model file missing (a notice, no crash).
- **Depends on:** 4

### Step 9: Suggester
- **Problem:** Reuse `ai/proc.py` from Step 6 for both text adapters, and give text jobs their own temporary working folders outside `<data dir>/image-jobs` (startup cleanup removes marked folders there). Add the settings store and routes (`GET`/`PUT /api/settings` with the floors and ceilings of section 4, kept in the `settings` table; the limits and the text-model choice list live once in `config.py`). Add the `TextProvider` interface with a fake, a Codex text adapter (`codex.cmd exec --skip-git-repo-check --ephemeral --sandbox read-only -C <empty dir> -`, prompt on stdin, model from the settings; list the CLI's real model ids first and record them in `config.py`), and the Claude adapter (`claude -p --model <from settings> --tools "" --strict-mcp-config --no-session-persistence --setting-sources project`, prompt on stdin, empty temporary working folder, timeout 60 s, never `--bare`; try `--output-format json --json-schema`, fall back to extracting JSON from text). Build the suggester: batch call every `suggest_interval_s` (skipped when nothing new has arrived, and while paused), right after a steering note, and on "suggest now"; strict validation against the one kind list; drip one every `drip_interval_s`; expire after `SUGGESTION_TTL_S`; approval applies the suggestion to the state (scene, activity, NPC, enemy, action set; in the lobby, `character` for a seat). Add the approve and steer routes and publish `suggestions`.
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #9
- **Flags:** --reviewers code --isolation worktree
- **Produces:** suggestions offered, expired and applied through the API.
- **Files:** `src/dnd/ai/claude_cli.py`, `src/dnd/ai/codex_text.py`, `src/dnd/settings.py`, `src/dnd/api/settings.py`, `src/dnd/config.py`, `tests/test_settings.py`, `src/dnd/ai/suggester.py`, `src/dnd/ai/prompts.py`, `src/dnd/ai/providers.py`, `src/dnd/api/play.py`, `src/dnd/game/engine.py`, `src/dnd/app.py`, `tests/test_suggester.py`, `tests/test_claude_cli.py`
- **Done when:** pytest passes with the fake provider and a fake clock, including: four suggestions are released one drip interval apart; changing `suggest_interval_s` or `drip_interval_s` through `PUT /api/settings` changes the pace of the running suggester, a value below its floor is refused with 422 `out_of_range`, and pausing stops calls; no call is made when nothing new has arrived; the `suggest` task uses the provider and model in the settings (checked with two fakes); approving one after 2 minutes returns 410 `suggestion_expired`; approving a `scene` appends `scene_set` and approving an `action_set` shows buttons in the child view; malformed or wrong-kind provider output is dropped with a notice; a steering note and the session seed appear in the next prompt, and a note triggers a call; transcript text containing `& | % ^ "` reaches the provider's stdin unchanged. Separately, the saved evidence shows one real batch fetched by each adapter (Claude with the hardened flags, and Codex) with command, model, seconds and whether the schema flag worked.
- **Depends on:** 5, 8

### Step 10: Suggestion strip and steering on the parent page
- **Problem:** Facts from Step 9 for this page: "suggest now" forces one call even when nothing new has arrived; pausing suggestions drops unreleased cards and ignores a late reply, cards already shown keep their expiry, and after un-pausing no new batch comes until something new is said or "suggest now" is pressed (say so near the pause switch); `GET /api/settings` returns the values with their floors, ceilings and the model choice list. Build the suggestion strip (cards appear as they are released, show a countdown, vanish at expiry, one tap approves), a "suggest now" button, the lobby's character-name suggestion on the player card, the steering note box, and the settings panel (sliders or steppers bounded by the limits the server returns, pause switches, and a provider and model picker per text task).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #10
- **Flags:** --reviewers code --isolation worktree
- **Produces:** the parent approves suggestions and steers from the Play page.
- **Files:** `frontend/src/parent/components/SuggestionStrip.tsx`, `frontend/src/parent/components/ApprovalCard.tsx`, `frontend/src/parent/components/SteerBox.tsx`, `frontend/src/parent/components/SettingsPanel.tsx`, `frontend/src/parent/components/PlayerCard.tsx`, `frontend/src/parent/pages/Play.tsx`, `frontend/src/parent/pages/Lobby.tsx`
- **Done when:** vitest passes, including: a card appears on a `suggestions` message, disappears at its `expires_at`, approve calls the route and removes the card, a 410 removes the card with a small notice; the steer box posts the note and clears; the settings panel cannot be set below a floor, saves through `PUT /api/settings`, and shows the server's values after saving. `npm run typecheck` and `npm run build` succeed.
- **Depends on:** 9

### Step 11: End of session and the next session
- **Problem:** Implement End session as re-runnable sub-steps: write `summary.md` with the text provider using the `summary` task's model from the settings (a plain event digest if the provider fails), update `campaign.json` `story_so_far`, save characters and avatars to the campaign, delete pictures never approved, revoke the session's child tokens (Step 3 already revokes them in a hook after `session_ended` is appended and only logs a failure: move the revocation before the append and make a failure stop the End so it can be run again), then append `session_ended` last; a second End is a no-op. A new session in the same campaign offers the saved characters in the lobby and gives the suggester the story so far. Add the Ended page.
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #11
- **Flags:** --reviewers code --isolation worktree
- **Produces:** a saved session and a second session that continues it.
- **Files:** `src/dnd/ai/summarizer.py`, `src/dnd/api/sessions.py`, `src/dnd/game/engine.py`, `src/dnd/storage/campaigns.py`, `src/dnd/ai/prompts.py`, `frontend/src/parent/pages/Ended.tsx`, `frontend/src/parent/pages/Lobby.tsx`, `tests/test_end_session.py`
- **Done when:** pytest and vitest pass, including an integration test through the app: play a short scripted session, end it, then create `session-002` and see the prior characters offered, the story in the suggester prompt, approved pictures kept and unapproved ones gone, and the old child tokens refused; ending twice changes nothing; an End interrupted after the summary completes correctly when run again.
- **Depends on:** 7, 10

### Step 12: Launcher, real smoke gate, replay tool, README
- **Problem:** Note from Step 7 (confirmed with four real calls): the Codex picture tool writes its file as a separate local sandbox account, so a job folder made with `tempfile.mkdtemp` or a `0o700` mode (owner-only on Windows) leaves `picture.png` unreadable by the app even though the tool exits 0; the app's own plain `os.mkdir` job folders work. `scripts/smoke_real.py` and any real-call probe must use the app's job folders or a plain `mkdir`, never `mkdtemp`. Notes from Step 6: the picture request route answers 202, so the smoke script must wait for `image_ready` or `image_failed`; try running the picture and text tools without the operator's own hooks while keeping sign-in (for example `codex exec --ignore-user-config` or a config override, and the equivalent for `claude`), keep it only if a real call still works, and record the result; document `DND_IMAGE_PROVIDER` and `DND_WORK_DIR` in the README. Write `scripts/launch.ps1` (ASCII only: finds the LAN address, sets `DND_LAN_IP`, builds the frontend, starts the server on `0.0.0.0` so that both `http://localhost:8420/parent` on the host and `http://<lan-ip>:8420/child` on the children's devices connect; a server bound to one LAN address does not answer on `localhost` on Windows), `scripts/smoke_real.py` (starts the app with audio disabled and the real providers; runs one cycle: campaign, session, player, pair a child token, one real suggestion batch, one standing action set, one real picture, approve, check the child view and the gated file, end; exits non-zero on any failure) and `scripts/replay_transcript.py` (feeds a text file through the pipeline at a set pace). Write the README: first-run steps, firewall note, privacy rules and disclosure, where Codex leaves picture copies, how to stop and reset the PIN. Add a synthetic sample transcript.
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #12
- **Flags:** --reviewers code --isolation worktree
- **Produces:** one command to start; one command that proves the real loop works.
- **Files:** `scripts/launch.ps1`, `scripts/smoke_real.py`, `scripts/replay_transcript.py`, `README.md`, `LICENSE`, `tests/fixtures/sample_session.txt`
- **Done when:** `uv run python scripts/smoke_real.py` exits 0 on the host and its saved output names the real providers used and the seconds each took; the full pytest, vitest, ruff, ruff format check, mypy, typecheck and build gates pass; `launch.ps1` contains only ASCII.
- **Depends on:** 11

### Step 13: Turns
- **Problem:** Add encounters with turns. Backend: the three encounter events, `encounter` in the fold (`{order, index}` or null), the `/sessions/{sid}/encounter` route (start with a validated order of existing seats and enemy names, next, end), `quick` on action sets, automatic advance when a non-quick action set aimed at the current seat is resolved, the `turn` field in the child view, and the current turn in the suggester prompt. Parent Play page: an encounter panel (choose participants and order, whose turn, Next, End) and the action set editor defaulting to the current seat with a "quick action" checkbox. Child screens: a "Your turn" banner for the current seat and "<name>'s turn" for the others (all seats shown on the party screen).
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #15
- **Flags:** --reviewers code --isolation worktree
- **Produces:** turn-based encounters the parent runs from the Play page.
- **Files:** `src/dnd/game/events.py`, `src/dnd/game/state.py`, `src/dnd/game/engine.py`, `src/dnd/game/views.py`, `src/dnd/api/play.py`, `src/dnd/ai/prompts.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/components/EncounterPanel.tsx`, `frontend/src/parent/components/ActionSetEditor.tsx`, `frontend/src/parent/pages/Play.tsx`, `frontend/src/child/components/TurnBanner.tsx`, `frontend/src/child/App.tsx`, `tests/test_encounter.py`
- **Done when:** pytest and vitest pass, including an integration test through the app: start an encounter with two seats and one enemy; the first seat's child view has `turn.mine` true and the other's false; resolving a quick action keeps the turn; resolving a normal action advances it; Next on the enemy's turn wraps to the first seat; an order naming an unknown seat or enemy is refused; End clears `turn` from child views; the suggester prompt names whose turn it is; rebuilding state from the event file reproduces the encounter.
- **Depends on:** 12

### Step 14: Picture shelf and pre-generation
- **Problem:** Note from Step 6: allow pre-generation requests in the lobby as well as during play, and decide in this step whether a parent's scene picture request jumps ahead of a pre-generation backlog (recommended: yes). Add the campaign picture shelf. Storage: `shelf/` under the campaign with one JPEG and one small JSON (`shelf_id` = the image id, `title`, `created_at`) per picture; every approved scene picture is copied onto it with the scene title. Routes: list the shelf, pre-generate from a list of titles (background jobs through the existing image queue; results wait as pending shelf pictures until approved or rejected), and show a shelf picture in the open session (`shelf_image_shown`, which sets the main picture at once). The gated `/files` route serves a shelf picture to a child token only when it is the session's current main picture. Parent page: a shelf strip on the Play page (matching titles first when the scene changes), and a pre-generate box on the Lobby and Play pages.
- **Type:** code
- **Status:** DONE (2026-12-30)
- **Issue:** #16
- **Flags:** --reviewers code --isolation worktree
- **Produces:** instant pictures from a per-campaign shelf, and pictures prepared ahead of a session.
- **Files:** `src/dnd/storage/shelf.py`, `src/dnd/api/shelf.py`, `src/dnd/api/files.py`, `src/dnd/ai/image_jobs.py`, `src/dnd/game/events.py`, `src/dnd/game/state.py`, `src/dnd/game/engine.py`, `src/dnd/game/views.py`, `src/dnd/app.py`, `frontend/src/shared/types.ts`, `frontend/src/parent/components/ShelfStrip.tsx`, `frontend/src/parent/components/PregenerateBox.tsx`, `frontend/src/parent/pages/Play.tsx`, `frontend/src/parent/pages/Lobby.tsx`, `tests/test_shelf.py`
- **Done when:** pytest and vitest pass with the fake provider, including an integration test through the app: approving a scene picture puts it on the shelf with the scene title; showing a shelf picture changes the child view's main picture with no image job; pre-generating three titles creates three pending shelf pictures that are not listed on the shelf and not served to a child token until approved; a rejected one is deleted; a shelf picture that is not the current main picture is refused to a child token; more than 12 titles is refused; a second session in the campaign lists the first session's shelf.
- **Depends on:** 13

### Manual Steps
(These run after /build-phase completes. Operator drives; M1 can be run for the operator in the build window, except the second-device checks.)

### Step M1: Observation run (15 minutes, real providers, no children)
- **Source step:** Step 12
- **Issue:** #13
- **Status:** host-only part run 2026-12-30 (findings in `docs/runs/`); operator approved M1 as passed 2026-12-30
- **Commands:**
  ```powershell
  cd <repo>
  powershell -File scripts\launch.ps1
  ```
  ```powershell
  uv run python scripts/replay_transcript.py tests/fixtures/sample_session.txt --minutes 15
  ```
- **What to look for:**
  | Check | Expected outcome |
  |---|---|
  | Suggestions | One appears about every 10 s and each is gone 2 minutes later |
  | Pictures | A pending picture arrives after scene changes; none arrives while nothing changes |
  | Failures | A failed text or picture call shows a notice; play continues |
  | Shutdown | Stopping the server mid-picture leaves no stuck process and no half-written file |
  | Second device, per-child | A tablet or phone on the home network opens `http://<host-lan-ip>:8420/child`, pairs by code, and shows an approved picture and an action set |
  | Second device, party | The same device paired as `party` shows every seat |
  | Pending pictures | A pending picture's address opened on the child device is refused |
  | Findings | Timings and problems written to `docs/runs/` |

Problems found in M1 that would spoil play are fixed before M2.

### Step M2: Play test with the children
- **Source step:** whole plan
- **Issue:** #14
- **Commands:**
  ```powershell
  cd <repo>
  powershell -File scripts\launch.ps1
  ```
- **What to look for:**
  | Check | Expected outcome |
  |---|---|
  | Setup | New campaign and session, setup questions answered, both child devices paired by code |
  | Lobby | Two players added, avatars approved and visible top left with the name top middle |
  | Play | Transcript flows; at least one suggestion approved; at least one picture approved and shown; both children pick an action; one encounter run with turns |
  | End | Session ends; summary, characters and approved pictures are in the campaign folder |
  | Next session | A second session offers the same characters and continues the story |

After all Automated Steps complete: **Please run M1 next.**

### Phase 2: parent interface redesign and usability fixes

Planned 2026-12-30 after the walk-through of 28 sample workflows. The steps (15 to 42, and manual
step M3) are in `docs/plans/parent-redesign-plan.md`; the approved design is
`docs/parent-redesign/parent-redesign.html`. Order: Steps 15 to 32, then M3, then M2 (above), then
Steps 33 to 42.

## 12. Appendix

### Proven provider calls (2026-12-29)

- Picture: `codex exec --skip-git-repo-check --sandbox workspace-write -C <dir> "<prompt> ... Save it as scene.png in the current directory."` with codex-cli 0.174.0 (`image_generation` feature listed stable). Result: exit 0, 44 s, a 1536x1024 PNG of about 3 MB. The tool first writes under `%USERPROFILE%\.codex\generated_images\<id>\` and then copies the file into `<dir>`. The spike passed the prompt as an argument; the adapter must pass it on stdin (`codex exec` reads instructions from stdin when the prompt is `-` or absent).
- Text: `claude -p --model haiku "<prompt>"` (claude 2.1.352) returned a JSON array of four suggestions in 8 s as plain text. The spike did not use the hardened flags; Step 9 proves them.
- `codex` resolves to the npm shim `%APPDATA%\npm\codex.cmd` (not an `.exe`); Python `subprocess` without a shell must call `codex.cmd`. `claude` resolves to `%USERPROFILE%\.local\bin\claude.exe`. Resolve both with `shutil.which` at startup and report a notice if either is missing.
- Flags confirmed present in `codex exec --help`: `-i/--image <FILE>`, `-m/--model`, `-s/--sandbox`, `-C/--cd`, `--skip-git-repo-check`, `--ephemeral`, `--json`, `-o/--output-last-message`, `--output-schema`. In `claude --help`: `-p/--print`, `--model`, `--output-format`, `--json-schema`, `--system-prompt`, `--tools` ("" for none), `--no-session-persistence`, `--setting-sources`, `--strict-mcp-config`. `--bare` states that OAuth is never read, so it must not be used.
- When spawning `claude`, remove the parent's `CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT` and `CLAUDE_CODE_SESSION_ID` environment variables.

### Suggestion shape

```json
{"kind": "scene|activity|npc|enemy|action_set|character",
 "title": "short label (for character: the character name)",
 "detail": "one or two sentences",
 "choices": ["only for action_set: 2 to 4 short actions"],
 "seat": "only for character: p1..p8"}
```

### Toybox source files (read each and its imports before copying; paths under `..\toybox\`)

| File | Use | Known dependencies to handle |
|---|---|---|
| `src\toybox\core\errors.py` | copy | needed by `bind_guard.py`, `pubsub.py` |
| `src\toybox\core\{auth,pin,pin_rate_limit}.py` | copy | SQLite tables `auth_tokens`, `settings` (model: `src\toybox\db\migrations\0001_initial.sql`); argon2id via `argon2-cffi`; scopes reduced to `parent`, `child` |
| `src\toybox\core\bind_guard.py` (64 lines) | copy | `errors.py` |
| `src\toybox\core\pubsub.py` | copy | imports `ws/topics.py` and `errors.py` |
| `src\toybox\ws\{envelope,heartbeat,server}.py` | copy | `server.py` imports `toybox.db` (`connect`, `resolve_db_path`): point at `dnd.db`; Origin allow-list hardcodes port 4000 at lines 93-99: build from config |
| `src\toybox\api\auth_dep.py` | copy | imports `toybox.db` |
| `src\toybox\api\auth.py` | reference only | routes differ (`/api/auth/parent`, `/pair` keyed on a `children` table); rewrite |
| `src\toybox\audio\{capture,ring_buffer,vad,stt,devices}.py` | copy | `capture.py` imports `..metrics`: remove; `vad.py` needs `data/models/silero_vad.onnx` and does not download it |
| `src\toybox\audio\pipeline.py` | reference only | imports listening modes, mic state, db, trigger registry; rewrite |
| `src\toybox\storage\images.py` | take primitives only | magic-byte check, hash naming, staging and atomic rename, 15 MB cap; leave the database lookup behind |
| `frontend\src\child\{ws,wakeLock,tts}.ts`, `frontend\src\parent\ws.ts` | copy | - |
| `frontend\src\child\components\ChoiceButton.tsx`, `frontend\src\parent\components\Pin{Login,Setup}.tsx` | copy and adapt | - |

Toybox is under the MIT License by the same owner; this project uses the MIT License too.

### Decision Inventory

| ID | P/D | Choice (short) | Status |
|---|---|---|---|
| P1 | P | Loose kid D&D facilitator; parent host and child devices, like toybox | stands |
| P2 | P | Play organized as Campaign folders holding Session folders | stands |
| P3 | P | Whisper runs on the parent device | stands |
| P4 | P | Child view chosen per session: one device per child, or one shared party screen | stands |
| P5 | P | Pictures through the OpenAI subscription; speed over quality; Flare not required | stands |
| P6 | P | v0 is a thin full loop; things that cannot be done now may wait | stands |
| P7 | P | Not public until after the first play session | changed 2026-12-31: made public at the operator's word after his own trial use |
| P8 | P | Suggestions about one every 10 s, gone after 2 minutes; parent approves | stands |
| P9 | P | Scene picture about every 60 s (a setting); parent approves before children see it | changed 2026-12-30 by PR5 |
| P10 | P | Reuse toybox where useful; rewriting is allowed | stands |
| P11 | P | Plan and build in the dev main window | stands |
| P12 | P | Private GitHub repository now; switch to public after first play and a name check | changed 2026-12-31: switched to public at the operator's word; sensitive-information sweep run first |
| D1 | D | Start fresh and copy toybox modules; do not fork | stands |
| D2 | D | Pictures via Codex; text via Claude or Codex, model chosen per task (suggestions: Claude Haiku; summary: Claude Sonnet by default) | changed 2026-12-29 |
| D3 | D | Game data in folders with an append-only events file; SQLite only for auth | stands |
| D4 | D | Child devices pair with a 4-digit single-use code; never the parent PIN | stands |
| D5 | D | Two different picks: the parent decides; no automatic vote | stands |
| D6 | D | One tap picks; a "?" button beside each choice reads it aloud | changed 2026-12-29 |
| D7 | D | Picture timer skips when nothing changed; two picture jobs at a time | stands |
| D8 | D | One text call a minute and a card every 15 s by default; a settings panel slows or pauses it, with floors | changed 2026-12-29 |
| D9 | D | Keep approved pictures at session end; delete the rest | stands |
| D10 | D | Code and docs say Child A and Child B; `data/` never committed | stands |
| D11 | D | One LAN port, 8420, serving the built app and the API; dev server 4420 on this computer only | changed 2026-12-29 |
| D12 | D | Deferred: web-search avatars, button icons, stopping-point detection, old-picture reuse, fuller steering terminal | stands |
| D13 | D | The AI command-line tools run with no tools, prompt on stdin, in an empty folder, and are killed as a whole on timeout | stands |
| D14 | D | PIN setup only from the host itself; pairing codes rate limited | stands |
| D15 | D | Only one session open at a time; child tokens end with the session | stands |
| D16 | D | Pictures stored downscaled as JPEG (1280 px; avatars 512 px) | stands |
| P13 | P | Friend's ideas: adventure seed and turns with quick actions in v0 (Step 13); damage kinds, reactions and effects after first play | changed 2026-12-29 |
| P15 | P | Picture shelf: reuse approved pictures at once, and pre-generate pictures for a session (Step 14) | stands |
| P16 | P | Microphone pause switch on the parent page (Step 8) | stands |
| P17 | P | Storybook page at session end: good idea, much later, not in this plan | stands |
| P14 | P | Text model per task must be easy for the operator to change (settings panel picker, applies at once) | stands |
| D18 | D | Action sets can be aimed at one seat (`for_seat`), as the hook for turns | stands |
| D17 | D | Fourteen build steps (review split the auth, picture and suggestion steps); second-device check added to M1 | stands |
| PR1 | P | Parent page is four screens (Home, Get ready, Play, Wrap up); Play is a fixed top bar, "Ask the children" and a "Waiting for you" tray | decided 2026-12-30 |
| PR2 | P | Parent page is built for the host computer; a tablet gets a one-column fold | decided 2026-12-30 |
| PR3 | P | Tablets pair again each session, with codes shown without a click | decided 2026-12-30 |
| PR4 | P | A round is finished with "This happens" on a choice, with Undo; typed outcome optional | decided 2026-12-30 |
| PR5 | P | Pictures are made when asked; the timer is off by default and never runs during turns (changes P9) | decided 2026-12-30 |
| PR6 | P | Child screen: scene title with the picture, and a coloured read-aloud "your turn" with the avatar | decided 2026-12-30 |
| PR7 | P | Order: fixes and the Play screen, then the play test, then the other screens | decided 2026-12-30 |
| PR8 | P | A suggested set of choices is always ready where the parent asks the children | decided 2026-12-30 |
