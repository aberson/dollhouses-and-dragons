"""Play routes: the parent sets the scene and cast, shows action sets and resolves them; a child
device picks.

* ``POST /api/sessions/{sid}/state`` (parent) ``{op, title?, name?, detail?}`` -> ``{version}``.
  ``set_scene`` and ``set_activity`` take ``title`` (and an optional ``detail``); ``add_npc`` and
  ``add_enemy`` take ``name`` (and an optional ``detail``); ``remove_npc`` and ``remove_enemy``
  take ``name`` only. A field the op does not use is refused (422 ``invalid_request``). Adding a
  name already in the scene is 409 ``cast_name_taken``; removing one that is not is 404
  ``cast_member_not_found`` (names compare without case).
* ``POST /api/sessions/{sid}/action-sets`` (parent) ``{prompt, choices, for_seat?}`` ->
  ``{id, version}``: 2 to 4 choices; ``for_seat`` aims the buttons at one seat that has a player
  (404 ``seat_not_found`` otherwise). Showing a set replaces the one on screen.
* ``POST /api/sessions/{sid}/action-sets/{action_set}/resolve`` (parent) ``{outcome}`` ->
  ``{version}``; only the set on screen (409 ``action_set_not_current``). It clears the buttons.
* ``POST /api/child/pick`` (child token; the route lives in ``api/child.py``, the rule here)
  ``{action_set_id, choice_index}`` -> ``{version}``. Only the set on screen
  (409 ``action_set_not_current``: resolved, replaced or unknown), a valid index
  (422 ``invalid_choice``) and a seat the set is for (403 ``action_set_not_for_seat``; the party
  screen may pick on every set, as seat ``party``). A seat's later pick replaces its earlier one.
  Each pick also publishes ``picks`` ``{action_set_id, picks}`` to the parent.

Every route works only while the session is playing: before Start it is 409
``session_not_playing``; once the session has ended it is no longer the open session (409
``session_not_open``, or ``session_ended`` from the writer if the end lands meanwhile). Each
decision runs inside :meth:`Engine.transact`, under the session's lock. Every text field has a
length limit and goes through :func:`dnd.core.text.clean_text` (control and bidirectional-control
characters removed, whitespace collapsed), the same cleaning as player labels and names.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from dnd.api.auth_dep import Parent, require_parent
from dnd.api.deps import EngineDep
from dnd.api.sessions import SessionId, open_session_key
from dnd.core.errors import (
    ActionSetNotCurrentError,
    ActionSetNotForSeatError,
    AppError,
    CastMemberNotFoundError,
    CastNameTakenError,
    ChildSeatGoneError,
    InvalidChoiceError,
    InvalidRequestError,
    SeatNotFoundError,
    SessionNotPlayingError,
)
from dnd.core.pairing import PARTY_SEAT
from dnd.core.text import clean_text
from dnd.game.events import MAX_ACTION_CHOICES, MIN_ACTION_CHOICES
from dnd.game.state import STATUS_PLAYING, GameState, action_set_id, valid_order
from dnd.game.views import find_player, seat_fits_view_mode
from dnd.storage.paths import validate_action_set_id, validate_seat, validate_suggestion_id

MAX_TITLE_LENGTH: Final = 80
MAX_CAST_NAME_LENGTH: Final = 60
MAX_DETAIL_LENGTH: Final = 500
MAX_PROMPT_LENGTH: Final = 200
MAX_CHOICE_LENGTH: Final = 80
MAX_OUTCOME_LENGTH: Final = 300

# The limits the frontend mirrors (``PLAY_LIMITS`` in ``frontend/src/shared/types.ts``; a test
# compares them).
PLAY_LIMITS: Final = MappingProxyType(
    {
        "title": MAX_TITLE_LENGTH,
        "name": MAX_CAST_NAME_LENGTH,
        "detail": MAX_DETAIL_LENGTH,
        "prompt": MAX_PROMPT_LENGTH,
        "choice": MAX_CHOICE_LENGTH,
        "outcome": MAX_OUTCOME_LENGTH,
        "min_choices": MIN_ACTION_CHOICES,
        "max_choices": MAX_ACTION_CHOICES,
    }
)

router = APIRouter(prefix="/api/sessions", tags=["play"], dependencies=[Depends(require_parent)])

StateOp = Literal["set_scene", "set_activity", "add_npc", "remove_npc", "add_enemy", "remove_enemy"]
TitleField = Annotated[StrictStr, Field(max_length=MAX_TITLE_LENGTH)]
CastNameField = Annotated[StrictStr, Field(max_length=MAX_CAST_NAME_LENGTH)]
DetailField = Annotated[StrictStr, Field(max_length=MAX_DETAIL_LENGTH)]
ChoiceField = Annotated[StrictStr, Field(max_length=MAX_CHOICE_LENGTH)]


class StateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: StateOp
    title: TitleField | None = None
    name: CastNameField | None = None
    detail: DetailField | None = None


class ShowOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    for_seat: StrictStr | None = None
    seen_action_set_id: StrictStr | None = None
    seen_picks: Annotated[StrictInt, Field(ge=0)] | None = None

    def check(self, state: GameState) -> None:
        fields = self.model_fields_set & {"seen_action_set_id", "seen_picks"}
        if not fields:
            return
        if len(fields) != 2 or self.seen_picks is None:
            raise InvalidRequestError("Send both seen_action_set_id and seen_picks")
        shown = state.action_set or {}
        changed = shown.get("id") != self.seen_action_set_id
        if changed or len(shown.get("picks", {})) > self.seen_picks:
            raise AppError("The buttons or picks changed.", code="picks_changed", status=409)


class ActionSetBody(ShowOptions):
    prompt: Annotated[StrictStr, Field(max_length=MAX_PROMPT_LENGTH)]
    choices: Annotated[
        list[ChoiceField], Field(min_length=MIN_ACTION_CHOICES, max_length=MAX_ACTION_CHOICES)
    ]
    quick: StrictBool = False


class Participant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["seat", "enemy"]
    id: StrictStr


class EncounterBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["start", "next", "end"]
    order: list[Participant] | None = None


class ResolveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Annotated[StrictStr, Field(max_length=MAX_OUTCOME_LENGTH)] = ""
    choice_index: StrictInt | None = None


class PickBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_set_id: StrictStr
    choice_index: StrictInt


# --- pure decisions (run under the session lock) -------------------------------------------------


def require_playing(state: GameState) -> None:
    if state.status != STATUS_PLAYING:
        raise SessionNotPlayingError(f"the session is not being played (it is {state.status})")


# op -> (event type, the fields it takes: required first, then optional)
_STATE_OPS: Final[dict[str, tuple[str, str, tuple[str, ...]]]] = {
    "set_scene": ("scene_set", "title", ("detail",)),
    "set_activity": ("activity_set", "title", ("detail",)),
    "add_npc": ("npc_added", "name", ("detail",)),
    "add_enemy": ("enemy_added", "name", ("detail",)),
    "remove_npc": ("npc_removed", "name", ()),
    "remove_enemy": ("enemy_removed", "name", ()),
}


def state_event(body: StateBody) -> tuple[str, dict[str, str]]:
    """The event a state op appends, with its cleaned text (no state needed)."""
    event_type, required, optional = _STATE_OPS[body.op]
    given = {key: getattr(body, key) for key in ("title", "name", "detail")}
    unused = sorted(k for k, v in given.items() if v is not None and k not in (required, *optional))
    if unused:
        raise InvalidRequestError(f"{body.op} does not take {', '.join(unused)}")
    value = given[required]
    if value is None:
        raise InvalidRequestError(f"{body.op} needs a {required}")
    data = {required: clean_text(value, required)}
    for key in optional:
        raw = given[key]
        data[key] = clean_text(raw, key, allow_empty=True) if raw is not None else ""
    return event_type, data


def _cast(state: GameState, event_type: str) -> list[dict[str, str]]:
    return state.npcs if event_type.startswith("npc_") else state.enemies


def decide_state(
    state: GameState, event_type: str, data: dict[str, str]
) -> Sequence[tuple[str, object]]:
    require_playing(state)
    if event_type in ("npc_added", "enemy_added", "npc_removed", "enemy_removed"):
        who = "NPC" if event_type.startswith("npc_") else "enemy"
        wanted = data["name"].casefold()
        match = next((m for m in _cast(state, event_type) if m["name"].casefold() == wanted), None)
        if event_type.endswith("_added") and match is not None:
            raise CastNameTakenError(f"an {who} called {match['name']} is already in the scene")
        if event_type.endswith("_removed"):
            if match is None:
                raise CastMemberNotFoundError(f"no {who} called {data['name']} is in the scene")
            data = {"name": match["name"]}  # the stored spelling, which the fold matches
    return [(event_type, data)]


def clean_action_set(body: ActionSetBody) -> dict[str, Any]:
    """The ``action_set_shown`` data: cleaned prompt and choices, a validated seat if any."""
    data: dict[str, Any] = {
        "prompt": clean_text(body.prompt, "prompt", allow_empty=True),
        "choices": [
            clean_text(choice, f"choice {n}") for n, choice in enumerate(body.choices, start=1)
        ],
    }
    if body.quick:
        data["quick"] = True
    if body.for_seat is not None:
        data["for_seat"] = validate_seat(body.for_seat)
    return data


def decide_show(
    state: GameState, data: dict[str, Any], options: ShowOptions | None = None
) -> Sequence[tuple[str, object]]:
    require_playing(state)
    if options:
        options.check(state)
        if options.for_seat is not None:
            data = {**data, "for_seat": validate_seat(options.for_seat)}
    seat = data.get("for_seat")
    if seat is not None and find_player(state, seat) is None:
        raise SeatNotFoundError(f"no player sits in seat {seat}")
    return [("action_set_shown", data)]


def _current(state: GameState, wanted_id: str) -> dict[str, Any]:
    current = state.action_set
    if current is None or current.get("id") != wanted_id:
        raise ActionSetNotCurrentError(f"{wanted_id} is not the action set on screen")
    return current


def decide_resolve(
    state: GameState, wanted_id: str, outcome: str, choice_index: int | None = None
) -> Sequence[tuple[str, object]]:
    require_playing(state)
    shown = _current(state, wanted_id)
    resolution: dict[str, Any] = {"action_set_id": wanted_id, "outcome": outcome}
    if choice_index is not None:
        if not 0 <= choice_index < len(shown["choices"]):
            raise InvalidChoiceError("choose a button on the current set")
        resolution["choice_index"] = choice_index
        resolution["outcome"] = outcome or shown["choices"][choice_index]
    events: list[tuple[str, object]] = [("action_resolved", resolution)]
    enc = state.encounter
    if enc and resolution["outcome"] and not shown.get("quick"):
        actor = enc["order"][enc["index"]]
        if actor == {"kind": "seat", "id": shown.get("for_seat")}:
            index = next_turn_index(enc)
            resolution["next_turn_index"] = index
            events.append(("turn_advanced", {"index": index}))
    return events


def decide_pick(
    state: GameState, *, seat: str, view_mode: str, wanted_id: str, choice_index: int
) -> Sequence[tuple[str, object]]:
    require_playing(state)
    if not seat_fits_view_mode(state, view_mode, seat):
        raise ChildSeatGoneError("this device's seat is not in the session; pair it again")
    current = _current(state, wanted_id)
    for_seat = current.get("for_seat")
    if for_seat is not None and seat not in (for_seat, PARTY_SEAT):
        raise ActionSetNotForSeatError("these buttons are for another player")
    if not 0 <= choice_index < len(current.get("choices", [])):
        raise InvalidChoiceError(f"choice {choice_index} is not one of the buttons")
    return [
        (
            "action_picked",
            {"action_set_id": wanted_id, "seat": seat, "choice_index": choice_index},
        )
    ]


# --- parent routes -------------------------------------------------------------------------------


def next_turn_index(encounter: dict[str, Any]) -> int:
    current: int = encounter["index"]
    return (current + 1) % len(encounter["order"])


def decide_encounter(state: GameState, body: EncounterBody) -> Sequence[tuple[str, object]]:
    require_playing(state)
    if body.op == "start":
        if state.encounter is not None or not body.order:
            raise InvalidRequestError("start needs a new encounter and at least one participant")
        order = [p.model_dump() for p in body.order]
        if not valid_order(state, order):
            raise InvalidRequestError("unknown or repeated encounter participant")
        return [("encounter_started", {"order": order})]
    if state.encounter is None or body.order is not None:
        raise InvalidRequestError("next and end need an active encounter and no order")
    if body.op == "next":
        return [("turn_advanced", {"index": next_turn_index(state.encounter), "manual": True})]
    return [("encounter_ended", {})]


@router.post("/{sid}/encounter")
async def post_encounter(
    session_id: SessionId, _: Parent, body: EncounterBody, engine: EngineDep
) -> dict[str, int]:
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    events = await engine.transact(*key, lambda state: decide_encounter(state, body))
    return {"version": events[-1].seq}


@router.post("/{sid}/state")
async def post_state(
    session_id: SessionId, _: Parent, body: StateBody, engine: EngineDep
) -> dict[str, int]:
    event_type, data = state_event(body)
    cid, sid = await asyncio.to_thread(open_session_key, engine, session_id)
    events = await engine.transact(cid, sid, lambda state: decide_state(state, event_type, data))
    return {"version": events[-1].seq}


@router.post("/{sid}/action-sets", status_code=status.HTTP_201_CREATED)
async def post_action_set(
    session_id: SessionId, _: Parent, body: ActionSetBody, engine: EngineDep
) -> dict[str, Any]:
    data = clean_action_set(body)
    cid, sid = await asyncio.to_thread(open_session_key, engine, session_id)
    events = await engine.transact(cid, sid, lambda state: decide_show(state, data, body))
    shown = events[-1]
    return {"id": action_set_id(shown.seq), "version": shown.seq}


def action_set_param(action_set: str) -> str:
    """Validate the ``{action_set}`` path segment (``act-<seq>``; 400 ``invalid_id`` otherwise)."""
    return validate_action_set_id(action_set)


ActionSetId = Annotated[str, Depends(action_set_param)]


@router.post("/{sid}/action-sets/{action_set}/reopen")
async def post_reopen(
    session_id: SessionId, wanted_id: ActionSetId, engine: EngineDep
) -> dict[str, int]:
    def decide(state: GameState) -> Sequence[tuple[str, object]]:
        require_playing(state)
        if state.undo is None or state.undo["action_set"]["id"] != wanted_id:
            raise AppError(
                "This round can no longer be reopened.", code="cannot_reopen", status=409
            )
        return [("action_reopened", {"action_set_id": wanted_id})]

    key = await asyncio.to_thread(open_session_key, engine, session_id)
    events = await engine.transact(*key, decide)
    return {"version": events[-1].seq}


@router.post("/{sid}/action-sets/{action_set}/resolve")
async def post_resolve(
    session_id: SessionId,
    wanted_id: ActionSetId,
    _: Parent,
    body: ResolveBody,
    engine: EngineDep,
) -> dict[str, int]:
    outcome = clean_text(body.outcome, "outcome", allow_empty=True)
    cid, sid = await asyncio.to_thread(open_session_key, engine, session_id)
    events = await engine.transact(
        cid, sid, lambda state: decide_resolve(state, wanted_id, outcome, body.choice_index)
    )
    return {"version": events[-1].seq}


class SteerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[StrictStr, Field(max_length=MAX_DETAIL_LENGTH)]


@router.post("/{sid}/steer")
async def post_steer(
    session_id: SessionId, body: SteerBody, engine: EngineDep, request: Request
) -> dict[str, int]:
    text = clean_text(body.text, "steering note")
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    events = await engine.transact(*key, lambda _: [("steer_note", {"text": text})])
    request.app.state.suggester.request(key)
    return {"version": events[-1].seq}


@router.post("/{sid}/suggest-now")
async def post_suggest_now(
    session_id: SessionId, engine: EngineDep, request: Request
) -> dict[str, int]:
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    request.app.state.suggester.request(key)
    return {"version": (await engine.load(*key)).state.version}


@router.post("/{sid}/suggested-set/another")
async def another_set(session_id: SessionId, engine: EngineDep, request: Request) -> dict[str, int]:
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    state = (await engine.load(*key)).state
    require_playing(state)
    suggester = request.app.state.suggester
    suggester.standing.another = key
    suggester.wake.set()
    return {"version": state.version}


@router.post("/{sid}/suggestions/{card_id}/dismiss")
async def dismiss_suggestion(
    session_id: SessionId, card_id: str, engine: EngineDep, request: Request
) -> dict[str, int]:
    wanted = validate_suggestion_id(card_id)
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    return {"version": await request.app.state.suggester.dismiss(key, wanted)}


@router.post("/{sid}/suggestions/{card_id}/approve")
async def approve_suggestion(
    session_id: SessionId,
    card_id: str,
    engine: EngineDep,
    request: Request,
    body: ShowOptions | None = None,
) -> dict[str, int]:
    wanted = validate_suggestion_id(card_id)
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    return {"version": await request.app.state.suggester.approve(key, wanted, body)}


__all__ = [
    "PLAY_LIMITS",
    "ActionSetBody",
    "PickBody",
    "ResolveBody",
    "StateBody",
    "decide_pick",
    "decide_resolve",
    "decide_show",
    "decide_state",
    "require_playing",
    "router",
]
