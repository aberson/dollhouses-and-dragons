"""Picture routes (parent): request a scene picture, approve or reject a pending one.

* ``POST /api/sessions/{sid}/images/request`` -> 202 ``{job_id, version}``: appends
  ``image_requested`` and returns at once; the job runs in the background
  (``ai/image_jobs.py``). Only while playing (409 ``session_not_playing``); refused with 409
  ``image_queue_full`` while :data:`dnd.config.MAX_OPEN_IMAGE_JOBS` jobs are open.
* ``POST /api/sessions/{sid}/images/{image_id}/approve`` -> ``{version}``: appends
  ``image_approved``; a scene picture becomes the session's main picture (the child view's
  ``main_image_url``).
* ``POST /api/sessions/{sid}/images/{image_id}/reject`` -> ``{version}``: appends
  ``image_rejected``, then deletes the file (by its exact name), unless an approved picture
  shares it.

``{image_id}`` must match the image id pattern (400 ``invalid_id``) and be pending in the open
session; an unknown id, one already approved or rejected, or the same id twice is 409
``image_not_pending``. Each decision runs inside :meth:`Engine.transact`; each change publishes
``images.pending``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request, status
from pydantic import BaseModel, StrictStr

from dnd.ai.image_jobs import ImageJobQueue
from dnd.api.auth_dep import Parent, require_parent
from dnd.api.deps import EngineDep
from dnd.api.sessions import SessionId, open_session_key
from dnd.core.errors import AppError, ImageNotPendingError
from dnd.core.text import strip_controls
from dnd.game.state import GameState
from dnd.game.views import find_player
from dnd.storage.images import delete_picture
from dnd.storage.paths import validate_image_id

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sessions", tags=["images"], dependencies=[Depends(require_parent)])


def get_image_jobs(request: Request) -> ImageJobQueue:
    queue = request.app.state.image_jobs
    assert isinstance(queue, ImageJobQueue)
    return queue


ImageJobsDep = Annotated[ImageJobQueue, Depends(get_image_jobs)]


def image_id_param(image_id: str) -> str:
    """Validate the ``{image_id}`` path segment (``img-<12 hex>.jpg``; 400 ``invalid_id``)."""
    return validate_image_id(image_id)


ImageId = Annotated[str, Depends(image_id_param)]


def _require_pending(state: GameState, image_id: str, *, shelf: bool) -> dict[str, Any]:
    for pending in state.pending_images:
        if pending["image_id"] == image_id and (pending["purpose"] == "shelf") == shelf:
            return pending
    raise ImageNotPendingError(f"{image_id} is not waiting for this approval")


def decide_approve(
    state: GameState, image_id: str, *, shelf: bool = False, keep_for_later: bool = False
) -> Sequence[tuple[str, object]]:
    pending = _require_pending(state, image_id, shelf=shelf)
    decision: dict[str, object] = {"image_id": image_id}
    if keep_for_later and pending["purpose"] == "scene":
        decision["keep_for_later"] = True
    events: list[tuple[str, object]] = [("image_approved", decision)]
    if pending["purpose"] == "avatar":
        seat = pending["seat"]
        player = find_player(state, seat)
        if (
            not player
            or not player["character_id"]
            or player["character_id"] != state.avatar_characters.get(image_id)
        ):
            raise ImageNotPendingError("The character changed. Redo this avatar.")
        events.append(
            (
                "avatar_approved",
                {"seat": seat, "character_id": player["character_id"], "image_id": image_id},
            )
        )
    return events


def decide_reject(
    state: GameState, image_id: str, delete: dict[str, bool], *, shelf: bool = False
) -> Sequence[tuple[str, object]]:
    _require_pending(state, image_id, shelf=shelf)
    delete["file"] = image_id not in state.approved_images and image_id != state.main_image_id
    return [("image_rejected", {"image_id": image_id})]


class ScenePictureRequest(BaseModel):
    description: StrictStr = ""


@router.post("/{sid}/images/request", status_code=status.HTTP_202_ACCEPTED)
async def post_image_request(
    session_id: SessionId,
    _: Parent,
    engine: EngineDep,
    jobs: ImageJobsDep,
    body: ScenePictureRequest | None = None,
) -> dict[str, Any]:
    cid, sid = await asyncio.to_thread(open_session_key, engine, session_id)
    description = strip_controls(body.description) if body else ""
    if len(description) > 400:
        raise AppError(
            "Picture description exceeds 400 characters", code="out_of_range", status=422
        )
    event = await jobs.request_scene(cid, sid, description)
    return {"job_id": event.data["job_id"], "version": event.seq}


@router.post("/{sid}/images/{image_id}/approve")
async def post_image_approve(
    session_id: SessionId,
    image_id: ImageId,
    _: Parent,
    engine: EngineDep,
    jobs: ImageJobsDep,
    keep_for_later: Annotated[bool, Body(embed=True)] = False,
) -> dict[str, int]:
    cid, sid = await asyncio.to_thread(open_session_key, engine, session_id)
    events = await engine.transact(
        cid, sid, lambda state: decide_approve(state, image_id, keep_for_later=keep_for_later)
    )
    await jobs.publish_pending(cid, sid)
    return {"version": events[-1].seq}


@router.post("/{sid}/images/{image_id}/reject")
async def post_image_reject(
    session_id: SessionId, image_id: ImageId, _: Parent, engine: EngineDep, jobs: ImageJobsDep
) -> dict[str, int]:
    cid, sid = await asyncio.to_thread(open_session_key, engine, session_id)
    delete: dict[str, bool] = {}
    events = await engine.transact(cid, sid, lambda state: decide_reject(state, image_id, delete))
    if delete.get("file"):
        try:
            await asyncio.to_thread(delete_picture, engine.paths.images_dir(cid, sid), image_id)
        except OSError as exc:
            log.warning("could not delete rejected picture %s: %s", image_id, exc)
    await jobs.publish_pending(cid, sid)
    return {"version": events[-1].seq}


__all__ = ["decide_approve", "decide_reject", "get_image_jobs", "router"]
