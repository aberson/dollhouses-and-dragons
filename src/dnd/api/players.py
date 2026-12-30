"""Player routes: add a player to a seat of the open session, and set a seat's character.

``POST /api/sessions/{sid}/players`` ``{label, character_name?}`` -> ``{seat, version}`` and
``POST /api/sessions/{sid}/players/{seat}/character`` ``{character_name}`` -> ``{version}``.

Seats are given in order (``p1``, ``p2``, ...) up to the session's ``players`` option and never
past the 8-seat maximum. A character name becomes a character id by the plan's section 3 rule
(slug of the name, ``character`` when the slug is empty, a reserved device name gets ``-2``);
when that id is already saved in the campaign the saved character is reused, saved name and all.
Two seats of one session never hold the same character (409 ``character_taken``).

Every decision runs inside :meth:`Engine.transact`, under the session's lock, so two requests at
once cannot take the same seat or the same character. Each appended event publishes a
``session.state`` signal.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from dnd.api.auth_dep import Parent, require_parent
from dnd.api.deps import EngineDep
from dnd.api.sessions import SessionId, open_session_key
from dnd.config import MAX_PLAYERS
from dnd.core.errors import (
    CharacterTakenError,
    InvalidNameError,
    PlayersFullError,
    SeatNotFoundError,
)
from dnd.game.engine import Engine
from dnd.game.state import GameState
from dnd.game.views import find_player
from dnd.storage.campaigns import character_id_for, list_characters
from dnd.storage.paths import validate_seat
from dnd.storage.sessions import read_session

MAX_LABEL_LENGTH: Final = 40
MAX_CHARACTER_NAME_LENGTH: Final = 60

router = APIRouter(prefix="/api/sessions", tags=["players"], dependencies=[Depends(require_parent)])

LabelField = Annotated[StrictStr, Field(min_length=1, max_length=MAX_LABEL_LENGTH)]
CharacterNameField = Annotated[StrictStr, Field(min_length=1, max_length=MAX_CHARACTER_NAME_LENGTH)]


class AddPlayerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: LabelField
    character_name: CharacterNameField | None = None


class CharacterBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    character_name: CharacterNameField


def seat_param(seat: str) -> str:
    """Validate the ``{seat}`` path segment (``p1``..``p8``; 400 ``invalid_id`` otherwise)."""
    return validate_seat(seat)


Seat = Annotated[str, Depends(seat_param)]


def clean_text(value: str, what: str) -> str:
    """Collapse runs of whitespace and trim; empty after that is 422 ``invalid_name``."""
    cleaned = " ".join(value.split())
    if not cleaned:
        raise InvalidNameError(f"{what} must not be empty")
    return cleaned


@dataclass(frozen=True, slots=True)
class Character:
    character_id: str
    name: str


def resolve_character(typed: str, saved: dict[str, str]) -> Character:
    """The character a typed name means: a saved one with the same id, or a new one."""
    display = clean_text(typed, "character name")
    character_id = character_id_for(display)
    if character_id in saved:
        return Character(character_id, saved[character_id])
    return Character(character_id, display)


def _check_free(state: GameState, character: Character, seat: str) -> None:
    for player in state.players:
        if player.get("seat") != seat and player.get("character_id") == character.character_id:
            raise CharacterTakenError(
                f"seat {player['seat']} already plays {player.get('name') or 'that character'}"
            )


def _character_event(seat: str, character: Character) -> tuple[str, object]:
    return (
        "character_set",
        {"seat": seat, "character_id": character.character_id, "name": character.name},
    )


def seat_limit(session_record: dict[str, Any]) -> int:
    options = session_record.get("options")
    wanted = options.get("players") if isinstance(options, dict) else None
    if not isinstance(wanted, int) or isinstance(wanted, bool):
        wanted = MAX_PLAYERS
    return max(0, min(wanted, MAX_PLAYERS))


def decide_add_player(
    state: GameState, *, label: str, character: Character | None, limit: int
) -> Sequence[tuple[str, object]]:
    taken = {player.get("seat") for player in state.players}
    if len(taken) >= limit:
        raise PlayersFullError(f"this session has room for {limit} players")
    seat = next(f"p{n}" for n in range(1, MAX_PLAYERS + 1) if f"p{n}" not in taken)
    events: list[tuple[str, object]] = [("player_added", {"seat": seat, "label": label})]
    if character is not None:
        _check_free(state, character, seat)
        events.append(_character_event(seat, character))
    return events


def decide_set_character(
    state: GameState, *, seat: str, character: Character
) -> Sequence[tuple[str, object]]:
    if find_player(state, seat) is None:
        raise SeatNotFoundError(f"no player sits in seat {seat}")
    _check_free(state, character, seat)
    return [_character_event(seat, character)]


def _saved_names(engine: Engine, campaign_id: str) -> dict[str, str]:
    return {c["character_id"]: c["name"] for c in list_characters(engine.paths, campaign_id)}


def _lobby_inputs(
    engine: Engine, session_id: str, *, want_saved: bool
) -> tuple[str, str, int, dict[str, str]]:
    """Blocking reads: the open session's key, its seat limit and the campaign's saved names."""
    cid, sid = open_session_key(engine, session_id)
    limit = seat_limit(read_session(engine.paths, cid, sid))
    saved = _saved_names(engine, cid) if want_saved else {}
    return cid, sid, limit, saved


@router.post("/{sid}/players", status_code=status.HTTP_201_CREATED)
async def post_player(
    session_id: SessionId, _: Parent, body: AddPlayerBody, engine: EngineDep
) -> dict[str, Any]:
    label = clean_text(body.label, "label")
    cid, sid, limit, saved = await asyncio.to_thread(
        _lobby_inputs, engine, session_id, want_saved=body.character_name is not None
    )
    character = (
        resolve_character(body.character_name, saved) if body.character_name is not None else None
    )
    events = await engine.transact(
        cid,
        sid,
        lambda state: decide_add_player(state, label=label, character=character, limit=limit),
    )
    return {"seat": events[0].data["seat"], "version": events[-1].seq}


@router.post("/{sid}/players/{seat}/character")
async def post_character(
    session_id: SessionId, seat: Seat, _: Parent, body: CharacterBody, engine: EngineDep
) -> dict[str, int]:
    cid, sid, _limit, saved = await asyncio.to_thread(
        _lobby_inputs, engine, session_id, want_saved=True
    )
    character = resolve_character(body.character_name, saved)
    events = await engine.transact(
        cid, sid, lambda state: decide_set_character(state, seat=seat, character=character)
    )
    return {"version": events[-1].seq}


__all__ = [
    "MAX_CHARACTER_NAME_LENGTH",
    "MAX_LABEL_LENGTH",
    "Character",
    "decide_add_player",
    "decide_set_character",
    "resolve_character",
    "router",
]
