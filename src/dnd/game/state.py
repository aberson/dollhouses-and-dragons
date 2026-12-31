"""The game state: a pure fold over the session's events.

``fold`` reads no clock and does no I/O. Its output depends only on the events (and an optional
starting state, which it copies and never mutates), so rebuilding from ``events.jsonl`` always
gives the same state the server holds in memory.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Final

from dnd.game.events import EVENT_TYPES, Event
from dnd.storage.paths import IMAGE_ID_RE

STATUS_LOBBY: Final = "lobby"
STATUS_PLAYING: Final = "playing"
STATUS_ENDED: Final = "ended"


def action_set_id(seq: int) -> str:
    """The id of the action set an ``action_set_shown`` event with this ``seq`` shows."""
    return f"act-{seq}"


def _empty_title_detail() -> dict[str, str]:
    return {"title": "", "detail": ""}


@dataclass
class GameState:
    """The section 3 game state, plus ``jobs``, ``approved_images`` and ``rejected_images``
    (fold-internal; never shown to a client)."""

    status: str = STATUS_LOBBY
    version: int = 0
    players: list[dict[str, Any]] = field(default_factory=list)
    scene: dict[str, str] = field(default_factory=_empty_title_detail)
    activity: dict[str, str] = field(default_factory=_empty_title_detail)
    npcs: list[dict[str, str]] = field(default_factory=list)
    enemies: list[dict[str, str]] = field(default_factory=list)
    main_image_id: str | None = None
    main_from_shelf: bool = False
    pending_images: list[dict[str, Any]] = field(default_factory=list)
    action_set: dict[str, Any] | None = None
    rounds: list[dict[str, Any]] = field(default_factory=list)
    undo: dict[str, Any] | None = None
    encounter: dict[str, Any] | None = None
    steer_notes: list[str] = field(default_factory=list)
    last_picture_subject: tuple[object, ...] | None = None
    avatar_references: dict[str, str] = field(default_factory=dict)
    avatar_characters: dict[str, str] = field(default_factory=dict)
    open_jobs: list[str] = field(default_factory=list)
    # job_id -> {"purpose", "seat"} for requested pictures that have no result yet.
    jobs: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Every picture approved in this session (fold-internal): such a file is never deleted by a
    # later reject, and a new result with the same content is not offered again.
    approved_images: list[str] = field(default_factory=list)
    # Derived shelf metadata lets recovery finish an interrupted approval copy.
    pending_scene_titles: dict[str, str] = field(default_factory=dict)
    shelf_entries: dict[str, tuple[str, str]] = field(default_factory=dict)
    # Every picture rejected in this session (fold-internal): its file is deleted, so a later
    # result with the same content is refused rather than offered with no file behind it.
    rejected_images: list[str] = field(default_factory=list)

    def picture_subject(self) -> tuple[object, ...]:
        return (
            self.scene,
            self.activity,
            [p["name"] for p in self.players],
            self.npcs,
            self.enemies,
        )

    def to_dict(self) -> dict[str, Any]:
        """The client-facing shape (section 3 of the plan)."""
        return copy.deepcopy(
            {
                "status": self.status,
                "version": self.version,
                "players": self.players,
                "scene": self.scene,
                "activity": self.activity,
                "npcs": self.npcs,
                "enemies": self.enemies,
                "main_image_id": self.main_image_id,
                "pending_images": self.pending_images,
                "action_set": self.action_set,
                "encounter": self.encounter,
                "steer_notes": self.steer_notes,
                "open_jobs": self.open_jobs,
                "jobs": [
                    {"job_id": key, **{k: job[k] for k in PUBLIC_JOB_FIELDS if k in job}}
                    for key, job in self.jobs.items()
                ],
            }
        )


def _text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ""


def _opt_text(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) and value else None


def _find_player(state: GameState, seat: str) -> dict[str, Any] | None:
    for player in state.players:
        if player["seat"] == seat:
            return player
    return None


def _session_started(state: GameState, event: Event) -> None:
    if state.status == STATUS_LOBBY:
        state.status = STATUS_PLAYING


def _session_ended(state: GameState, event: Event) -> None:
    state.encounter = None
    state.action_set = None
    state.status = STATUS_ENDED
    state.avatar_references.clear()


def _player_added(state: GameState, event: Event) -> None:
    seat = _text(event.data, "seat")
    if not seat or _find_player(state, seat) is not None:
        return
    state.players.append(
        {
            "seat": seat,
            "label": _text(event.data, "label"),
            "character_id": None,
            "name": None,
            "avatar_image_id": None,
        }
    )


def _character_set(state: GameState, event: Event) -> None:
    player = _find_player(state, _text(event.data, "seat"))
    if player is None:
        return
    if player["character_id"] != _opt_text(event.data, "character_id"):
        player["avatar_image_id"] = None
        state.avatar_references.pop(player["seat"], None)
    player["character_id"] = _opt_text(event.data, "character_id")
    player["name"] = _opt_text(event.data, "name")


def _avatar_approved(state: GameState, event: Event) -> None:
    player = _find_player(state, _text(event.data, "seat"))
    if player is None:
        return
    image = _opt_text(event.data, "image_id")
    player["avatar_image_id"] = image
    if image and image not in state.approved_images:
        state.approved_images.append(image)


def _scene_set(state: GameState, event: Event) -> None:
    state.scene = {"title": _text(event.data, "title"), "detail": _text(event.data, "detail")}


def _activity_set(state: GameState, event: Event) -> None:
    state.activity = {"title": _text(event.data, "title"), "detail": _text(event.data, "detail")}


def _npc_added(state: GameState, event: Event) -> None:
    state.npcs.append({"name": _text(event.data, "name"), "detail": _text(event.data, "detail")})


def _enemy_added(state: GameState, event: Event) -> None:
    state.enemies.append({"name": _text(event.data, "name"), "detail": _text(event.data, "detail")})


def _npc_removed(state: GameState, event: Event) -> None:
    name = _text(event.data, "name")
    state.npcs = [n for n in state.npcs if n["name"] != name]


def _enemy_removed(state: GameState, event: Event) -> None:
    name = _text(event.data, "name")
    state.enemies = [e for e in state.enemies if e["name"] != name]


def _retain_participants(state: GameState) -> None:
    """Preserve the current actor, or pass to the next remaining actor when one leaves."""
    encounter = state.encounter
    if encounter is None:
        return
    order = encounter["order"]
    available = _participants(state)
    kept = [actor for actor in order if (actor["kind"], actor["id"]) in available]
    if len(kept) == len(order):
        return
    if not kept:
        state.encounter = None
        return
    index = encounter["index"]
    next_actor = next(actor for actor in order[index:] + order[:index] if actor in kept)
    state.encounter = {"order": kept, "index": kept.index(next_actor)}


def current_turn(state: GameState, seat: str | None = None) -> dict[str, Any] | None:
    if state.encounter is None:
        return None
    actor = state.encounter["order"][state.encounter["index"]]
    name = actor["id"]
    if actor["kind"] == "seat":
        player = _find_player(state, name)
        name = player["name"] if player and player.get("name") else "Someone"
    result = {"current_name": name, "mine": actor["kind"] == "seat" and actor["id"] == seat}
    if seat == "party" and actor["kind"] == "seat":
        result["party_seat"] = actor["id"]
    return result


def _encounter_started(state: GameState, event: Event) -> None:
    order = event.data.get("order")
    if state.status == STATUS_PLAYING and valid_order(state, order):
        state.encounter = {"order": copy.deepcopy(order), "index": 0}


def _participants(state: GameState) -> set[tuple[str, str]]:
    return {("seat", p["seat"]) for p in state.players} | {
        ("enemy", e["name"]) for e in state.enemies
    }


def valid_order(state: GameState, order: object) -> bool:
    if not isinstance(order, list) or not order:
        return False
    available = _participants(state)
    for actor in order:
        if not isinstance(actor, dict) or set(actor) != {"kind", "id"}:
            return False
        if not isinstance(actor["kind"], str) or not isinstance(actor["id"], str):
            return False
        key = (actor["kind"], actor["id"])
        if key not in available:
            return False
        available.remove(key)
    return True


def _turn_advanced(state: GameState, event: Event) -> None:
    _set_turn_index(state, event.data.get("index"))


def _set_turn_index(state: GameState, index: object) -> None:
    if state.encounter and type(index) is int and 0 <= index < len(state.encounter["order"]):
        state.encounter["index"] = index


def _encounter_ended(state: GameState, event: Event) -> None:
    state.encounter = None


def _no_visible_change(state: GameState, event: Event) -> None:
    """Suggestions are held by the suggester, not the fold; only ``version`` moves."""


def _record_round(state: GameState, result: str, **detail: Any) -> None:
    if state.action_set is not None:
        state.rounds.insert(0, {**copy.deepcopy(state.action_set), "result": result, **detail})
        del state.rounds[10:]


def _action_set_shown(state: GameState, event: Event) -> None:
    _record_round(state, "replaced", outcome="")
    raw = event.data.get("choices")
    choices = [c for c in raw if isinstance(c, str)] if isinstance(raw, list) else []
    state.action_set = {
        "id": action_set_id(event.seq),
        "prompt": _text(event.data, "prompt"),
        "choices": choices,
        "for_seat": _opt_text(event.data, "for_seat"),
        "picks": {},
        **({"quick": True} if event.data.get("quick") is True else {}),
    }


def _action_picked(state: GameState, event: Event) -> None:
    current = state.action_set
    if current is None or current["id"] != event.data.get("action_set_id"):
        return
    seat = _text(event.data, "seat")
    index = event.data.get("choice_index")
    if not seat or not isinstance(index, int) or isinstance(index, bool):
        return
    if 0 <= index < len(current["choices"]):
        current["picks"][seat] = index


def _action_resolved(state: GameState, event: Event) -> None:
    current = state.action_set
    if current is not None and current["id"] == event.data.get("action_set_id"):
        # Keep resolution and its turn change durable in the same log record.
        # The subsequent turn_advanced notification repeats the absolute index.
        state.undo = {
            "action_set": current,
            "turn_index": state.encounter["index"] if state.encounter else None,
            "next_turn_index": event.data.get("next_turn_index"),
            "seq": event.seq,
            "oldest": state.rounds[-1] if len(state.rounds) == 10 else None,
        }
        outcome = _text(event.data, "outcome")
        index = event.data.get("choice_index")
        _record_round(
            state,
            "resolved" if outcome or index is not None else "taken_down",
            outcome=outcome,
            choice_index=index,
            advanced="next_turn_index" in event.data,
        )
        _set_turn_index(state, event.data.get("next_turn_index"))
        state.action_set = None


def _action_reopened(state: GameState, event: Event) -> None:
    undo = state.undo
    if undo and undo["action_set"]["id"] == event.data.get("action_set_id"):
        state.action_set = undo["action_set"]
        _set_turn_index(state, undo["turn_index"])
        state.rounds.pop(0)
        if undo["oldest"] is not None:
            state.rounds.append(undo["oldest"])
        state.undo = None


PUBLIC_JOB_FIELDS = ("purpose", "seat", "title", "requested_at", "origin", "description")


def _image_requested(state: GameState, event: Event) -> None:
    job_id = _text(event.data, "job_id")
    if not job_id or job_id in state.jobs:
        return
    state.jobs[job_id] = {
        "purpose": _text(event.data, "purpose") or "scene",
        "seat": _opt_text(event.data, "seat"),
        "requested_at": event.ts,
        "origin": event.data.get("origin", "parent"),
        "title": "Avatar",
    }
    if state.jobs[job_id]["purpose"] == "scene":
        state.jobs[job_id]["title"] = state.scene["title"] or "Scene picture"
        if description := _opt_text(event.data, "description"):
            state.jobs[job_id]["description"] = description
        state.last_picture_subject = copy.deepcopy(state.picture_subject())
    elif state.jobs[job_id]["purpose"] == "shelf":
        state.jobs[job_id]["title"] = _text(event.data, "title")
    elif state.jobs[job_id]["purpose"] == "avatar":
        player = _find_player(state, _text(event.data, "seat"))
        if player is not None:
            state.jobs[job_id]["title"] = player["name"] or "Avatar"
            state.jobs[job_id]["character_id"] = player["character_id"]
            reference = _opt_text(event.data, "reference")
            if reference:
                state.avatar_references[player["seat"]] = reference
    state.open_jobs.append(job_id)


def _close_job(state: GameState, job_id: str) -> dict[str, Any] | None:
    meta = state.jobs.pop(job_id, None)
    if job_id in state.open_jobs:
        state.open_jobs.remove(job_id)
    return meta


def _image_ready(state: GameState, event: Event) -> None:
    meta = _close_job(state, _text(event.data, "job_id"))
    image_id = _text(event.data, "image_id")
    if meta is None or not image_id:
        return
    if meta["purpose"] == "scene":
        state.pending_scene_titles[image_id] = meta["title"]
    if meta.get("character_id"):
        state.avatar_characters[image_id] = meta["character_id"]
    state.pending_images.append(
        {
            "image_id": image_id,
            **{key: meta[key] for key in PUBLIC_JOB_FIELDS if key in meta},
        }
    )


def _image_failed(state: GameState, event: Event) -> None:
    job = _close_job(state, _text(event.data, "job_id"))
    if job and job["purpose"] == "avatar":
        state.avatar_references.pop(job["seat"], None)


def _take_pending(state: GameState, image_id: str) -> dict[str, Any] | None:
    for pending in state.pending_images:
        if pending["image_id"] == image_id:
            if pending["purpose"] == "avatar":
                state.avatar_references.pop(pending["seat"], None)
            state.avatar_characters.pop(image_id, None)
            state.pending_images.remove(pending)
            return pending
    return None


def _image_approved(state: GameState, event: Event) -> None:
    image_id = _text(event.data, "image_id")
    pending = _take_pending(state, image_id)
    if pending is None:
        return
    if image_id not in state.approved_images:
        state.approved_images.append(image_id)
    if pending["purpose"] in ("scene", "shelf"):
        title = (
            state.pending_scene_titles.pop(image_id, None)
            or pending.get("title")
            or "Scene picture"
        )
        state.shelf_entries[image_id] = (title, event.ts)
    if pending["purpose"] == "scene" and not event.data.get("keep_for_later"):
        state.main_image_id = image_id
        state.main_from_shelf = False


def _shelf_image_shown(state: GameState, event: Event) -> None:
    image = _text(event.data, "shelf_id")
    if IMAGE_ID_RE.fullmatch(image) and state.status == STATUS_PLAYING:
        state.main_image_id = image
        state.main_from_shelf = True


def _image_rejected(state: GameState, event: Event) -> None:
    image_id = _text(event.data, "image_id")
    pending = _take_pending(state, image_id)
    state.pending_scene_titles.pop(image_id, None)
    if pending is not None and image_id not in state.rejected_images:
        state.rejected_images.append(image_id)


def _steer_note(state: GameState, event: Event) -> None:
    state.steer_notes.append(_text(event.data, "text"))


_Handler = Callable[[GameState, Event], None]

HANDLERS: Final[dict[str, _Handler]] = {
    "session_started": _session_started,
    "player_added": _player_added,
    "character_set": _character_set,
    "avatar_approved": _avatar_approved,
    "scene_set": _scene_set,
    "activity_set": _activity_set,
    "npc_added": _npc_added,
    "enemy_added": _enemy_added,
    "npc_removed": _npc_removed,
    "enemy_removed": _enemy_removed,
    "suggestion_offered": _no_visible_change,
    "suggestion_approved": _no_visible_change,
    "suggestion_dismissed": _no_visible_change,
    "action_set_shown": _action_set_shown,
    "action_picked": _action_picked,
    "action_resolved": _action_resolved,
    "action_reopened": _action_reopened,
    "image_requested": _image_requested,
    "image_ready": _image_ready,
    "image_failed": _image_failed,
    "image_approved": _image_approved,
    "shelf_image_shown": _shelf_image_shown,
    "image_rejected": _image_rejected,
    "encounter_started": _encounter_started,
    "turn_advanced": _turn_advanced,
    "encounter_ended": _encounter_ended,
    "steer_note": _steer_note,
    "session_ended": _session_ended,
}

if set(HANDLERS) != set(EVENT_TYPES):  # pragma: no cover - guarded by a test as well
    raise RuntimeError("state fold must handle exactly the event types in game/events.py")


def fold(events: Iterable[Event], start: GameState | None = None) -> GameState:
    """Apply ``events`` in order to a copy of ``start`` (or an empty state) and return it."""
    state = copy.deepcopy(start) if start is not None else GameState()
    for event in events:
        handler = HANDLERS.get(event.type)
        if handler is None:
            raise ValueError(f"unknown event type: {event.type!r}")
        if state.undo:
            if event.type in {
                "action_set_shown",
                "encounter_started",
                "encounter_ended",
                "player_added",
                "enemy_added",
                "enemy_removed",
                "session_ended",
            }:
                state.undo = None
            elif event.type == "turn_advanced":
                automatic = (
                    event.seq == state.undo["seq"] + 1
                    and event.data.get("index") == state.undo["next_turn_index"]
                    and not event.data.get("manual")
                )
                if not automatic:
                    state.undo = None
        handler(state, event)
        _retain_participants(state)
        state.version = event.seq
    return state


def apply(state: GameState, event: Event) -> GameState:
    """Return a new state with one more event applied; ``state`` is left unchanged."""
    return fold((event,), state)
