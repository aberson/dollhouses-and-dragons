"""The gated picture route: ``GET /api/files/{cid}/{sid}/{image_id}``.

Not a static mount, because it checks approval for child tokens:

* a **parent** token gets any stored picture of any session (pending, approved, of an ended
  session), or 404 ``image_not_found``;
* a **child** token (accepted only while its session is the open one) gets a picture only when
  the token is bound to that same session, its seat still fits the session, and the picture is
  the session's approved main picture, the one its view shows. Anything else (pending, rejected,
  an older picture, another session's) is 403 ``not_approved``, decided before the file system is
  looked at, so a child cannot learn which files exist.

The three ids are checked against their patterns (400 ``invalid_id``) before any file access, and
the path is built by :meth:`DataPaths.image_file`, which checks it is inside the data folder.
Responses carry ``Cache-Control: no-store`` (a picture must not outlive its approval in a cache)
and ``X-Content-Type-Options: nosniff``.

The character route serves the campaign's saved avatar to the parent. Children can fetch
only the approved session image for their own seat, or all shown seats on a party device.
"""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from dnd.api.auth_dep import RequireScope
from dnd.api.deps import EngineDep
from dnd.core.auth import TokenScope, TokenSubject
from dnd.core.errors import ImageNotFoundError, NotApprovedError
from dnd.game.engine import Engine
from dnd.game.views import seat_fits_view_mode, session_view_mode
from dnd.storage.paths import (
    validate_campaign_id,
    validate_character_id,
    validate_image_id,
    validate_session_id,
)
from dnd.storage.sessions import read_session
from dnd.storage.shelf import on_shelf

require_parent_or_child: Final = RequireScope({TokenScope.parent, TokenScope.child})
ParentOrChild = Annotated[TokenSubject, Depends(require_parent_or_child)]

router = APIRouter(prefix="/api/files", tags=["files"])

PICTURE_HEADERS: Final = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def child_may_see(
    engine: Engine,
    subject: TokenSubject,
    cid: str,
    sid: str,
    image_id: str,
    *,
    allow_avatar: bool = True,
) -> bool:
    """Whether a child token may fetch this picture (blocking: reads the session record)."""
    if (subject.campaign_id, subject.session_id) != (cid, sid):
        return False
    state = engine.peek_state(cid, sid)
    view_mode = session_view_mode(read_session(engine.paths, cid, sid))
    if not seat_fits_view_mode(state, view_mode, subject.seat):
        return False
    return state.main_image_id == image_id or (
        allow_avatar
        and any(
            p["avatar_image_id"] == image_id and subject.seat in (p["seat"], "party")
            for p in state.players
        )
    )


@router.get("/{cid}/shelf/{image_id}")
def get_shelf_picture(
    cid: str, image_id: str, subject: ParentOrChild, engine: EngineDep
) -> FileResponse:
    campaign = validate_campaign_id(cid)
    image = validate_image_id(image_id)
    if subject.scope is TokenScope.child:
        sid = subject.session_id
        if not sid or not child_may_see(engine, subject, campaign, sid, image, allow_avatar=False):
            raise NotApprovedError("This shelf picture is not showing on this screen")
    if not on_shelf(engine.paths, campaign, image):
        raise ImageNotFoundError("shelf picture not found")
    return FileResponse(
        engine.paths.shelf_file(campaign, image),
        media_type="image/jpeg",
        headers=dict(PICTURE_HEADERS),
    )


@router.get("/{cid}/characters/{character_id}")
def get_character_avatar(
    cid: str, character_id: str, subject: ParentOrChild, engine: EngineDep
) -> FileResponse:
    campaign = validate_campaign_id(cid)
    character = validate_character_id(character_id)
    if subject.scope is TokenScope.parent:
        path = engine.paths.character_avatar(campaign, character)
    else:
        sid = subject.session_id
        if subject.campaign_id != campaign or not sid:
            raise NotApprovedError("This avatar is not approved for this screen")
        state = engine.peek_state(campaign, sid)
        for player in state.players:
            image = player["avatar_image_id"]
            if (
                player["character_id"] == character
                and subject.seat in (player["seat"], "party")
                and image
                and child_may_see(engine, subject, campaign, sid, image)
            ):
                path = engine.paths.image_file(campaign, sid, image)
                break
        else:
            raise NotApprovedError("This avatar is not approved for this screen")
    if not path.is_file():
        raise ImageNotFoundError("avatar not found")
    return FileResponse(path, media_type="image/jpeg", headers=dict(PICTURE_HEADERS))


# Plain ``def``: the state and file checks are blocking, so they run in the threadpool.
@router.get("/{cid}/{sid}/{image_id}")
def get_session_picture(
    cid: str, sid: str, image_id: str, subject: ParentOrChild, engine: EngineDep
) -> FileResponse:
    campaign_id = validate_campaign_id(cid)
    session_id = validate_session_id(sid)
    picture_id = validate_image_id(image_id)
    if subject.scope is not TokenScope.parent and not child_may_see(
        engine, subject, campaign_id, session_id, picture_id
    ):
        raise NotApprovedError("this picture has not been approved for this screen")
    path = engine.paths.image_file(campaign_id, session_id, picture_id)
    if not path.is_file() and on_shelf(engine.paths, campaign_id, picture_id):
        state = engine.peek_state(campaign_id, session_id)
        if state.main_from_shelf and state.main_image_id == picture_id:
            path = engine.paths.shelf_file(campaign_id, picture_id)
    if not path.is_file():
        raise ImageNotFoundError("picture not found")
    return FileResponse(path, media_type="image/jpeg", headers=dict(PICTURE_HEADERS))


__all__ = ["PICTURE_HEADERS", "child_may_see", "router"]
