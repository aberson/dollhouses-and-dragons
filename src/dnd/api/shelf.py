"""Campaign picture shelf and parent approval routes."""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from dnd.api.auth_dep import require_parent
from dnd.api.campaigns import CampaignId
from dnd.api.deps import EngineDep, PathsDep
from dnd.api.images import ImageJobsDep, decide_approve, decide_reject
from dnd.api.play import TitleField, require_playing
from dnd.api.sessions import SessionId, open_session_key
from dnd.core.errors import ImageNotFoundError, SessionNotOpenError
from dnd.core.text import clean_text
from dnd.game.engine import Engine
from dnd.game.state import GameState
from dnd.storage.images import delete_picture
from dnd.storage.paths import validate_image_id
from dnd.storage.shelf import list_shelf, on_shelf

router = APIRouter(prefix="/api", tags=["shelf"], dependencies=[Depends(require_parent)])


class TitlesBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    titles: Annotated[list[TitleField], Field(min_length=1, max_length=12)]


def campaign_session(engine: Engine, cid: str) -> tuple[str, str]:
    key = engine.current_session_snapshot()
    if not key or key[0] != cid:
        raise SessionNotOpenError("This campaign has no open session")
    return key


@router.get("/campaigns/{cid}/shelf")
def get_shelf(campaign_id: CampaignId, paths: PathsDep) -> list[dict[str, Any]]:
    return list_shelf(paths, campaign_id)


@router.post("/campaigns/{cid}/shelf/pregenerate", status_code=202)
async def pregenerate(
    campaign_id: CampaignId, body: TitlesBody, engine: EngineDep, jobs: ImageJobsDep
) -> dict[str, list[str]]:
    key = await asyncio.to_thread(campaign_session, engine, campaign_id)
    titles = [clean_text(title, "title") for title in body.titles]
    return {"job_ids": await jobs.request_shelf(*key, titles)}


@router.post("/campaigns/{cid}/shelf/{shelf_id}/approve")
async def approve(
    campaign_id: CampaignId, shelf_id: str, engine: EngineDep, jobs: ImageJobsDep
) -> dict[str, bool]:
    image = validate_image_id(shelf_id)
    key = await asyncio.to_thread(campaign_session, engine, campaign_id)
    await engine.transact(*key, lambda state: decide_approve(state, image, shelf=True))
    await jobs.publish_pending(*key)
    return {"ok": True}


@router.post("/campaigns/{cid}/shelf/{shelf_id}/reject")
async def reject(
    campaign_id: CampaignId, shelf_id: str, engine: EngineDep, jobs: ImageJobsDep
) -> dict[str, bool]:
    image = validate_image_id(shelf_id)
    key = await asyncio.to_thread(campaign_session, engine, campaign_id)
    delete: dict[str, bool] = {}
    await engine.transact(*key, lambda state: decide_reject(state, image, delete, shelf=True))
    if delete["file"]:
        await asyncio.to_thread(delete_picture, engine.paths.images_dir(*key), image)
    await jobs.publish_pending(*key)
    return {"ok": True}


@router.post("/sessions/{sid}/shelf/{shelf_id}/show")
async def show(session_id: SessionId, shelf_id: str, engine: EngineDep) -> dict[str, int]:
    image = validate_image_id(shelf_id)
    key = await asyncio.to_thread(open_session_key, engine, session_id)
    if not await asyncio.to_thread(on_shelf, engine.paths, key[0], image):
        raise ImageNotFoundError("shelf picture not found")

    def decide(state: GameState) -> list[tuple[str, object]]:
        require_playing(state)
        return [("shelf_image_shown", {"shelf_id": image})]

    events = await engine.transact(*key, decide)
    return {"version": events[-1].seq}
