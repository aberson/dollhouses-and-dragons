"""Campaign routes: list, create, read, and create a session in a campaign."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from dnd.ai.summarizer import owed_summaries
from dnd.api.auth_dep import Parent, require_parent
from dnd.api.deps import EngineDep, PathsDep
from dnd.config import MAX_NAME_LENGTH
from dnd.core.errors import SessionNotFoundError
from dnd.storage.campaigns import (
    avatar_url,
    create_campaign,
    list_campaigns,
    list_characters,
    read_campaign,
)
from dnd.storage.paths import DataPaths, validate_campaign_id
from dnd.storage.sessions import SessionOptions, list_session_ids, read_session

# The router-level dependency runs before any other dependency of a route (including id
# validation), so a request without a parent token learns nothing about the route's inputs.
router = APIRouter(
    prefix="/api/campaigns", tags=["campaigns"], dependencies=[Depends(require_parent)]
)

# Refused with 422 before any work; clean_name applies the same limit after trimming.
NameField = Annotated[StrictStr, Field(max_length=MAX_NAME_LENGTH)]


def campaign_id_param(cid: str) -> str:
    """Validate the ``{cid}`` path segment before anything else touches it."""
    return validate_campaign_id(cid)


CampaignId = Annotated[str, Depends(campaign_id_param)]


class CreateCampaignBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NameField


class CreateSessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NameField
    options: SessionOptions


def saved_characters(paths: DataPaths, campaign_id: str) -> list[dict[str, Any]]:
    return [
        {
            "character_id": c["character_id"],
            "name": c["name"],
            "avatar_url": avatar_url(campaign_id, c["character_id"]) if c["has_avatar"] else None,
        }
        for c in list_characters(paths, campaign_id)
    ]


@router.get("")
def get_campaigns(_: Parent, paths: PathsDep) -> list[dict[str, Any]]:
    return [{"id": c.id, "name": c.name, "sessions": c.sessions} for c in list_campaigns(paths)]


@router.post("", status_code=status.HTTP_201_CREATED)
def post_campaign(_: Parent, body: CreateCampaignBody, engine: EngineDep) -> dict[str, Any]:
    record = create_campaign(engine.paths, body.name, engine.clock())
    return {"id": record["id"], "name": record["name"]}


@router.get("/{cid}")
def get_campaign(campaign_id: CampaignId, _: Parent, paths: PathsDep) -> dict[str, Any]:
    pending = next(owed_summaries(paths, campaign_id), None)
    record = read_campaign(paths, campaign_id)
    sessions = []
    for sid in list_session_ids(paths, campaign_id):
        try:
            session = read_session(paths, campaign_id, sid)
        except SessionNotFoundError:
            continue  # a folder left without session.json by an interrupted create
        sessions.append(
            {"id": sid, "name": str(session.get("name", sid)), "status": session.get("status")}
        )
    return {
        "id": campaign_id,
        "name": record.get("name", campaign_id),
        "summary_pending": pending,
        "story_so_far": record.get("story_so_far", ""),
        "characters": saved_characters(paths, campaign_id),
        "sessions": sessions,
    }


@router.post("/{cid}/sessions", status_code=status.HTTP_201_CREATED)
async def post_session(
    campaign_id: CampaignId, _: Parent, body: CreateSessionBody, engine: EngineDep, request: Request
) -> dict[str, Any]:
    record = await engine.create_session(
        campaign_id, body.name, body.options, request.app.state.summaries.finish
    )
    await request.app.state.audio.refresh()
    return {"id": record["id"]}
