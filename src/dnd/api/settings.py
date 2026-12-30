"""Parent controls for the scene picture timer."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt

from dnd.api.auth_dep import require_parent
from dnd.api.deps import EngineDep
from dnd.config import DEFAULT_PICTURE_INTERVAL_S, MAX_PICTURE_INTERVAL_S, MIN_PICTURE_INTERVAL_S
from dnd.core.errors import AppError
from dnd.storage.picture_settings import picture_values

router = APIRouter(prefix="/api/settings", dependencies=[Depends(require_parent)])


class PictureSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    picture_interval_s: StrictInt | None = None
    mic_paused: StrictBool | None = None
    pictures_paused: StrictBool | None = None


@router.get("")
def get_settings(engine: EngineDep) -> dict[str, Any]:
    values, _ = picture_values(engine.paths, engine.current_session_snapshot())
    limits = {
        "min": MIN_PICTURE_INTERVAL_S,
        "max": MAX_PICTURE_INTERVAL_S,
        "default": DEFAULT_PICTURE_INTERVAL_S,
    }
    return {"values": values, "limits": {"picture_interval_s": limits}, "text_model_choices": []}


@router.put("")
async def put_settings(
    engine: EngineDep, body: PictureSettings, request: Request
) -> dict[str, Any]:
    interval = body.picture_interval_s
    if interval is not None and not MIN_PICTURE_INTERVAL_S <= interval <= MAX_PICTURE_INTERVAL_S:
        raise AppError("Picture interval is outside its limits", code="out_of_range", status=422)
    # Each new session starts from its own interval option.
    session = await asyncio.to_thread(engine.current_session_snapshot)
    if interval is not None and session is None:
        raise AppError("Open a session to set its interval", code="no_open_session", status=409)
    values, _ = await asyncio.to_thread(
        picture_values, engine.paths, session, body.model_dump(exclude_none=True)
    )
    if body.mic_paused is not None:
        await request.app.state.audio.refresh()
    return {"values": values}
