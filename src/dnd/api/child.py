"""Child routes: ``GET /api/child/view``, the approval-only view for a paired device.

A child token is accepted only while its session is the open one (``RequireScope``: a token of an
ended or another session is 401 ``auth_invalid``). Its seat must still fit the session: a player
seat that has no player, a player seat in a party session or ``party`` in a per-child session is
403 ``child_seat_gone``. The view itself is built by :func:`dnd.game.views.build_child_view`.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dnd.api.auth_dep import Child, require_child
from dnd.api.deps import EngineDep
from dnd.core.errors import ChildSeatGoneError
from dnd.game.views import build_child_view, seat_fits_view_mode, session_view_mode
from dnd.storage.sessions import read_session

router = APIRouter(prefix="/api/child", tags=["child"], dependencies=[Depends(require_child)])


# Plain ``def``: the session record and state reads are blocking, so they run in the threadpool.
@router.get("/view")
def get_child_view(subject: Child, engine: EngineDep) -> dict[str, Any]:
    # RequireScope has checked the token is bound to the open session.
    assert subject.campaign_id is not None and subject.session_id is not None
    cid, sid = subject.campaign_id, subject.session_id
    view_mode = session_view_mode(read_session(engine.paths, cid, sid))
    state = engine.peek_state(cid, sid)
    if not seat_fits_view_mode(state, view_mode, subject.seat):
        raise ChildSeatGoneError("this device's seat is not in the session; pair it again")
    assert subject.seat is not None
    return build_child_view(
        state, campaign_id=cid, session_id=sid, view_mode=view_mode, seat=subject.seat
    )
