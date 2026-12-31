"""Session routes: the parent view of the one open session, and Start."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, Field

from dnd.ai.summarizer import prepare_end
from dnd.api.auth import is_loopback_peer, peer_address
from dnd.api.auth_dep import AuthDb, AuthNow, Parent, require_parent
from dnd.api.campaigns import saved_characters
from dnd.api.deps import EngineDep
from dnd.core.auth import live_child_seats
from dnd.core.errors import (
    AppError,
    NoOpenSessionError,
    NoPlayersError,
    SessionAlreadyStartedError,
    SessionNotOpenError,
)
from dnd.game.engine import Engine
from dnd.game.state import STATUS_LOBBY, GameState
from dnd.game.views import build_parent_view
from dnd.storage.campaigns import list_campaign_ids
from dnd.storage.paths import validate_campaign_id, validate_session_id

# The router-level dependency runs before any other dependency (including id validation), so a
# request without a parent token learns nothing about the route's inputs.
router = APIRouter(
    prefix="/api/sessions", tags=["sessions"], dependencies=[Depends(require_parent)]
)


def session_id_param(sid: str) -> str:
    """Validate the ``{sid}`` path segment before anything else touches it."""
    return validate_session_id(sid)


SessionId = Annotated[str, Depends(session_id_param)]


def open_session_key(engine: Engine, session_id: str) -> tuple[str, str]:
    """``(campaign_id, session_id)`` when ``session_id`` is the one open session, else 409.

    Blocking (reads files): call it from a plain ``def`` route or a worker thread. An ended
    session is never the open one; a session that ends after this check is refused by the
    engine (``session_ended``).
    """
    current = engine.current_session_snapshot()
    if current is None or current[1] != session_id:
        raise SessionNotOpenError(f"session {session_id} is not the open session")
    return current


# Build the disk-backed fields in a worker, then add the loop-owned live suggestions.
def _parent_snapshot(engine: EngineDep, conn: AuthDb, now: AuthNow) -> dict[str, Any]:
    current = engine.current_session_snapshot()
    if current is None:
        raise NoOpenSessionError("no session is open")
    cid, sid = current
    return build_parent_view(
        engine.paths,
        engine.peek_state(cid, sid),
        cid,
        sid,
        saved_characters=saved_characters(engine.paths, cid),
        paired_seats=live_child_seats(conn, cid, sid, now=now()),
    )


@router.get("/current")
async def get_current_session(
    _: Parent, engine: EngineDep, conn: AuthDb, now: AuthNow, request: Request
) -> dict[str, Any]:
    view = await asyncio.to_thread(_parent_snapshot, engine, conn, now)
    key = view["campaign"]["id"], view["session"]["id"]
    view["devices"] = request.app.state.pubsub.devices(
        key, view["child_views"], view["paired_seats"]
    )
    view["suggestions"] = request.app.state.suggester.visible(key)
    suggester = request.app.state.suggester
    view["suggested_set"] = suggester.standing.value if suggester.key == key else None
    return view


@router.get("/{sid}/transcript")
async def get_transcript(
    session_id: SessionId, engine: EngineDep, request: Request
) -> dict[str, Any]:
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    audio = request.app.state.audio
    return {
        "mic_paused": audio.paused,
        "lines": list(audio.recent) if key == audio.key else [],
        "status": audio.status if key == audio.key else "Not listening",
    }


class ReplayLine(BaseModel):
    campaign_id: str
    text: str = Field(min_length=1, max_length=4096)


@router.post("/{sid}/transcript/replay")
async def replay_line(
    session_id: SessionId, _: Parent, body: ReplayLine, engine: EngineDep, request: Request
) -> dict[str, bool]:
    if not is_loopback_peer(peer_address(request)):
        raise AppError("Replay runs on the host", status=403, code="replay_loopback_only")
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    audio = request.app.state.audio
    if key != (body.campaign_id, session_id) or audio.key != key:
        raise SessionNotOpenError("the original session is no longer open")
    if audio.paused:
        raise AppError("The microphone is paused", status=409, code="mic_paused")
    audio.record_line(key, body.text, 1.0)
    return {"accepted": True}


def decide_start(state: GameState) -> Sequence[tuple[str, object]]:
    """``session_started`` once, from the lobby, with at least one player."""
    if state.status != STATUS_LOBBY:
        raise SessionAlreadyStartedError("the session has already started")
    if not state.players:
        raise NoPlayersError("add at least one player before starting")
    return [("session_started", {})]


@router.post("/{sid}/start")
async def post_start(session_id: SessionId, _: Parent, engine: EngineDep) -> dict[str, int]:
    cid, sid = await asyncio.to_thread(open_session_key, engine, session_id)
    events = await engine.transact(cid, sid, decide_start)
    return {"version": events[-1].seq}


def _end_key(engine: Engine, sid: str, campaign_id: str | None) -> tuple[str, str]:
    if campaign_id is not None:
        return validate_campaign_id(campaign_id), sid
    current = engine.current_session_snapshot()
    if current and current[1] == sid:
        return current
    matches = [
        cid
        for cid in list_campaign_ids(engine.paths)
        if engine.paths.session_file(cid, sid).is_file()
    ]
    if len(matches) == 1:
        return matches[0], sid
    raise SessionNotOpenError("select the campaign of the session to end")


@router.post("/{sid}/end")
async def post_end(
    session_id: SessionId,
    _: Parent,
    engine: EngineDep,
    request: Request,
    background: BackgroundTasks,
    campaign_id: str | None = None,
) -> dict[str, int]:
    """End once. A campaign id keeps a retry bound to the same campaign across new games."""
    cid, sid = await asyncio.to_thread(_end_key, engine, session_id, campaign_id)
    events = await engine.transact(
        cid,
        sid,
        lambda state: [("session_ended", {})],
        prepare_end=lambda state: prepare_end(engine.paths, cid, sid, state),
    )
    background.add_task(request.app.state.summaries.finish, cid)
    if events:
        return {"version": events[-1].seq}
    await engine.recover_end_notifications((cid, sid))
    return {"version": (await engine.load(cid, sid)).last_seq}
