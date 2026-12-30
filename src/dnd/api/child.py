"""Child routes: ``GET /api/child/view``, the approval-only view for a paired device, and
``POST /api/child/pick`` ``{action_set_id, choice_index}`` -> ``{version}``, one tap on a button.

A child token is accepted only while its session is the open one (``RequireScope``: a token of an
ended or another session is 401 ``auth_invalid``). Its seat must still fit the session: a player
seat that has no player, a player seat in a party session or ``party`` in a per-child session is
403 ``child_seat_gone``. The view itself is built by :func:`dnd.game.views.build_child_view`;
the pick rules are :func:`dnd.api.play.decide_pick` (only the set on screen, a valid index, a seat
the set is for), decided under the session's lock. The pick is recorded for the token's own seat
(``party`` on a shared screen), never a seat the device names.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, Depends

from dnd.api.auth_dep import Child, require_child
from dnd.api.deps import EngineDep
from dnd.api.play import PickBody, decide_pick
from dnd.core.errors import ChildSeatGoneError
from dnd.game.state import GameState
from dnd.game.views import build_child_view, seat_fits_view_mode, session_view_mode
from dnd.storage.paths import validate_action_set_id
from dnd.storage.sessions import read_session
from dnd.ws.topics import Topic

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


@router.post("/pick")
async def post_pick(subject: Child, body: PickBody, engine: EngineDep) -> dict[str, int]:
    assert subject.campaign_id is not None and subject.session_id is not None
    cid, sid = subject.campaign_id, subject.session_id
    if subject.seat is None:
        raise ChildSeatGoneError("this device's seat is not in the session; pair it again")
    seat = subject.seat
    wanted_id = validate_action_set_id(body.action_set_id)
    view_mode = session_view_mode(await asyncio.to_thread(read_session, engine.paths, cid, sid))
    picks: dict[str, int] = {}

    def decide(state: GameState) -> Sequence[tuple[str, object]]:
        events = decide_pick(
            state,
            seat=seat,
            view_mode=view_mode,
            wanted_id=wanted_id,
            choice_index=body.choice_index,
        )
        current = state.action_set or {}
        picks.update(current.get("picks", {}), **{seat: body.choice_index})
        return events

    events = await engine.transact(cid, sid, decide)
    engine.publish(cid, sid, Topic.picks, {"action_set_id": wanted_id, "picks": picks})
    return {"version": events[-1].seq}
