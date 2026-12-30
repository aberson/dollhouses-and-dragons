"""Session routes: the parent view of the one open session."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dnd.api.auth_dep import Parent, require_parent
from dnd.api.campaigns import saved_characters
from dnd.api.deps import EngineDep
from dnd.core.errors import NoOpenSessionError
from dnd.game.engine import Engine
from dnd.storage.campaigns import read_campaign
from dnd.storage.sessions import read_session

router = APIRouter(
    prefix="/api/sessions", tags=["sessions"], dependencies=[Depends(require_parent)]
)


def build_parent_view(engine: Engine, campaign_id: str, session_id: str) -> dict[str, Any]:
    """The parent view with what exists so far (suggestions arrive in a later step).

    Read-only and blocking (file reads that may retry): call it from a worker thread, never on
    the event loop. It never loads or repairs a session (:meth:`Engine.peek_state`).
    """
    paths = engine.paths
    campaign = read_campaign(paths, campaign_id)
    session = read_session(paths, campaign_id, session_id)
    state = engine.peek_state(campaign_id, session_id)
    return {
        "campaign": {"id": campaign_id, "name": campaign.get("name", campaign_id)},
        "session": {
            "id": session_id,
            "name": session.get("name", session_id),
            "options": session.get("options", {}),
        },
        "state": state.to_dict(),
        "suggestions": [],
        "story_so_far": campaign.get("story_so_far", ""),
        "saved_characters": saved_characters(paths, campaign_id),
    }


# Plain ``def``: FastAPI runs it in the threadpool, so the blocking reads stay off the event loop.
@router.get("/current")
def get_current_session(_: Parent, engine: EngineDep) -> dict[str, Any]:
    current = engine.current_session_snapshot()
    if current is None:
        raise NoOpenSessionError("no session is open")
    return build_parent_view(engine, *current)
