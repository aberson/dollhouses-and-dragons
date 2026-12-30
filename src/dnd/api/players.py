"""Player routes: add a player to a seat of the open session, and set a seat's character.

``POST /api/sessions/{sid}/players`` ``{label, character_name?}`` -> ``{seat, version}`` and
``POST /api/sessions/{sid}/players/{seat}/character`` ``{character_name}`` -> ``{version}``.

Seats are given in order (``p1``, ``p2``, ...) up to the session's ``players`` option and never
past the 8-seat maximum. A character name becomes a character id by the plan's section 3 rule
(slug of the name, ``character`` when the slug is empty, a reserved device name gets ``-2``);
when that id is already saved in the campaign the saved character is reused, saved name and all.
A suffixed id (``nul-2`` for "Nul") is reused only when its holder's own name slugs to the same
base (``nul``); a holder of another name ("Nul 2") is unrelated, so the next free suffix is used.
Two seats of one session never hold the same character (409 ``character_taken``).

Labels and character names go through :func:`dnd.core.text.clean_text`: control and
bidirectional-control characters are removed and whitespace is collapsed.

Every decision runs inside :meth:`Engine.transact`, under the session's lock, so two requests at
once cannot take the same seat or the same character. Each appended event publishes a
``session.state`` signal.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from dnd.api.auth_dep import Parent, require_parent
from dnd.api.deps import EngineDep
from dnd.api.images import ImageJobsDep
from dnd.api.sessions import SessionId, open_session_key
from dnd.config import AVATAR_IMAGE_EDGE, MAX_PLAYERS, MAX_REFERENCE_BYTES, MULTIPART_OVERHEAD_BYTES
from dnd.core.errors import (
    AppError,
    CharacterTakenError,
    InvalidNameError,
    PlayersFullError,
    SeatNotFoundError,
)
from dnd.core.text import clean_text
from dnd.game.engine import Engine
from dnd.game.state import GameState
from dnd.game.views import find_player
from dnd.storage.campaigns import base_slug, id_candidates, list_characters
from dnd.storage.images import BadPictureError, downscale_to_jpeg
from dnd.storage.paths import CHARACTER_FALLBACK_ID, validate_seat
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


@dataclass(frozen=True, slots=True)
class Character:
    character_id: str
    name: str


def _session_holders(state: GameState | None) -> dict[str, str]:
    """``character_id -> name`` for the characters this session's seats hold."""
    holders: dict[str, str] = {}
    if state is None:
        return holders
    for player in state.players:
        character_id, name = player.get("character_id"), player.get("name")
        if isinstance(character_id, str) and isinstance(name, str):
            holders[character_id] = name
    return holders


def resolve_character(
    typed: str, saved: Mapping[str, str], state: GameState | None = None
) -> Character:
    """The character a typed name means: a saved one with the same id, or a new one.

    The first candidate id (the name's slug) is reused whenever it is saved. A suffixed candidate
    (only reached when the slug is a reserved device name, for example ``nul`` -> ``nul-2``)
    belongs to the typed name only if its holder's name has the same base slug; an unrelated
    holder, saved or in this session, is skipped for the next suffix.
    """
    display = clean_text(typed, "character name")
    base = base_slug(display, CHARACTER_FALLBACK_ID)
    in_session = _session_holders(state)
    for candidate in id_candidates(base):
        if candidate == base:
            if candidate in saved:
                return Character(candidate, saved[candidate])
            return Character(candidate, display)
        holder = saved.get(candidate, in_session.get(candidate))
        if holder is None:
            return Character(candidate, display)
        if base_slug(holder, CHARACTER_FALLBACK_ID) == base:
            return Character(candidate, holder)
    raise InvalidNameError("too many characters with this name")  # pragma: no cover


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
    state: GameState,
    *,
    label: str,
    character_name: str | None,
    saved: Mapping[str, str],
    limit: int,
) -> Sequence[tuple[str, object]]:
    taken = {player.get("seat") for player in state.players}
    if len(taken) >= limit:
        raise PlayersFullError(f"this session has room for {limit} players")
    seat = next(f"p{n}" for n in range(1, MAX_PLAYERS + 1) if f"p{n}" not in taken)
    events: list[tuple[str, object]] = [("player_added", {"seat": seat, "label": label})]
    if character_name is not None:
        character = resolve_character(character_name, saved, state)
        _check_free(state, character, seat)
        events.append(_character_event(seat, character))
    return events


def decide_set_character(
    state: GameState, *, seat: str, character_name: str, saved: Mapping[str, str]
) -> Sequence[tuple[str, object]]:
    if find_player(state, seat) is None:
        raise SeatNotFoundError(f"no player sits in seat {seat}")
    character = resolve_character(character_name, saved, state)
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
    if body.character_name is not None:
        clean_text(body.character_name, "character name")  # refuse a blank name before the lock
    events = await engine.transact(
        cid,
        sid,
        lambda state: decide_add_player(
            state, label=label, character_name=body.character_name, saved=saved, limit=limit
        ),
    )
    return {"seat": events[0].data["seat"], "version": events[-1].seq}


@router.post("/{sid}/players/{seat}/character")
async def post_character(
    session_id: SessionId, seat: Seat, _: Parent, body: CharacterBody, engine: EngineDep
) -> dict[str, int]:
    cid, sid, _limit, saved = await asyncio.to_thread(
        _lobby_inputs, engine, session_id, want_saved=True
    )
    events = await engine.transact(
        cid,
        sid,
        lambda state: decide_set_character(
            state, seat=seat, character_name=body.character_name, saved=saved
        ),
    )
    return {"version": events[-1].seq}


def _too_large() -> AppError:
    return AppError("Reference exceeds 15 MB", code="reference_too_large", status=413)


class _AvatarForm(MultiPartParser):
    """One file with a bounded payload; stop before an oversize part is spooled."""

    file_bytes = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.file_bytes += end - start
        if self.file_bytes > MAX_REFERENCE_BYTES:
            raise _too_large()
        super().on_part_data(data, start, end)


async def _avatar_reference(request: Request) -> bytes | None:
    limit = MAX_REFERENCE_BYTES + MULTIPART_OVERHEAD_BYTES
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal() or len(length) > 18:
            raise AppError("Invalid body length", code="invalid_reference", status=400)
        if int(length) > limit:
            raise _too_large()

    async def bounded_stream() -> AsyncGenerator[bytes, None]:
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > limit:
                raise _too_large()
            yield chunk

    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        async for chunk in bounded_stream():
            if chunk:
                raise AppError("Expected multipart form data", code="invalid_reference", status=415)
        return None
    try:
        form = await _AvatarForm(
            request.headers, bounded_stream(), max_files=1, max_fields=0
        ).parse()
    except MultiPartException as exc:
        raise AppError("Invalid multipart form", code="invalid_reference", status=400) from exc
    try:
        if not form:
            return None
        file = form.get("reference")
        if not isinstance(file, UploadFile):
            raise AppError("Expected a reference image", code="invalid_reference", status=415)
        return await asyncio.to_thread(
            downscale_to_jpeg, await file.read(), max_edge=AVATAR_IMAGE_EDGE
        )
    except BadPictureError as exc:
        raise AppError(
            "Use a PNG, JPEG or WebP image", code="invalid_reference", status=415
        ) from exc
    finally:
        await form.close()


@router.post("/{sid}/players/{seat}/avatar", status_code=status.HTTP_202_ACCEPTED)
async def post_avatar(
    session_id: SessionId,
    seat: Seat,
    _: Parent,
    engine: EngineDep,
    jobs: ImageJobsDep,
    request: Request,
    redo: str | None = None,
) -> dict[str, Any]:
    cid, sid = await asyncio.to_thread(open_session_key, engine, session_id)
    jpeg = await _avatar_reference(request)
    event = await jobs.request_avatar(cid, sid, seat, jpeg, redo=redo)
    return {"job_id": event.data["job_id"], "version": event.seq}


__all__ = [
    "MAX_CHARACTER_NAME_LENGTH",
    "MAX_LABEL_LENGTH",
    "Character",
    "decide_add_player",
    "decide_set_character",
    "resolve_character",
    "router",
]
