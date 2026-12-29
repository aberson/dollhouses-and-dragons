"""Session routes. Step 1: the parent view of the one open session."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from dnd.api.auth_stub import ParentSubject, require_parent
from dnd.api.campaigns import saved_characters
from dnd.api.deps import EngineDep
from dnd.core.errors import NoOpenSessionError
from dnd.game.engine import Engine
from dnd.storage.campaigns import read_campaign
from dnd.storage.sessions import read_session

router = APIRouter(prefix="/api/sessions", tags=["sessions"])

Parent = Annotated[ParentSubject, Depends(require_parent)]


def build_parent_view(engine: Engine, campaign_id: str, session_id: str) -> dict[str, Any]:
    """The parent view with what exists so far (suggestions arrive in a later step).

    Call it on the event loop thread only: :meth:`Engine.open_session` relies on running without
    a concurrent loader.
    """
    paths = engine.paths
    campaign = read_campaign(paths, campaign_id)
    session = read_session(paths, campaign_id, session_id)
    state = engine.state(campaign_id, session_id)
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


@router.get("/current")
async def get_current_session(_: Parent, engine: EngineDep) -> dict[str, Any]:
    current = engine.current_session()
    if current is None:
        raise NoOpenSessionError("no session is open")
    return build_parent_view(engine, *current)
