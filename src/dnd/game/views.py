"""The two views of a session: the parent view and the approval-only child view.

The **parent view** is everything the parent page needs: campaign, session (with its options),
the whole game state, the saved characters the lobby offers, and which seats have a live child
token.

The **child view** is what a child device may see, and it is built only from approval events and
parent-entered data, through the game state the fold keeps from them:

* a seat's ``name`` - ``character_set`` (typed by the parent, or a suggestion the parent approved);
* ``avatar_url`` - ``avatar_approved`` only;
* ``scene_title`` - ``scene_set`` (set by the parent, or an approved scene suggestion);
* ``main_image_url`` - a scene from ``image_approved`` or a parent-selected ``shelf_image_shown``;
* ``action_set`` - ``action_set_shown`` (shown by the parent), with only this device's own pick;
* ``turn`` - the current participant's approved character name or parent-selected enemy name,
  and whether the current seat matches the device.

The device sees neither the encounter order nor any pending suggestion or picture. In
``per-child`` mode, ``me`` is the device's seat and ``party`` is empty. A ``party`` screen
gets ``me: null`` and every seat in ``party``. ``version`` is the session's event counter,
the same number every ``session.state`` signal already carries to the device.
"""

from __future__ import annotations

from typing import Any, Final

from dnd.core.pairing import PARTY_SEAT
from dnd.game.state import GameState, current_turn
from dnd.storage.campaigns import read_campaign
from dnd.storage.paths import DataPaths
from dnd.storage.sessions import read_session

VIEW_MODE_PER_CHILD: Final = "per-child"
VIEW_MODE_PARTY: Final = "party"

# The keys of the child view, in the plan's order (section 6). A test checks the view has exactly
# these, and the frontend's ChildView type mirrors them.
CHILD_VIEW_KEYS: Final[tuple[str, ...]] = (
    "status",
    "version",
    "view_mode",
    "me",
    "party",
    "scene_title",
    "main_image_url",
    "action_set",
    "turn",
)
CHILD_SEAT_KEYS: Final[tuple[str, ...]] = ("seat", "name", "avatar_url")


def image_url(campaign_id: str, session_id: str, image_id: str) -> str:
    """The gated picture route (``GET /api/files/{cid}/{sid}/{image_id}``, built in Step 6)."""
    return f"/api/files/{campaign_id}/{session_id}/{image_id}"


def session_view_mode(session_record: dict[str, Any]) -> str:
    """The session's view mode from ``session.json`` (``per-child`` when unreadable)."""
    options = session_record.get("options")
    mode = options.get("view_mode") if isinstance(options, dict) else None
    return VIEW_MODE_PARTY if mode == VIEW_MODE_PARTY else VIEW_MODE_PER_CHILD


def find_player(state: GameState, seat: str) -> dict[str, Any] | None:
    for player in state.players:
        if player.get("seat") == seat:
            return player
    return None


def seat_fits_view_mode(state: GameState, view_mode: str, seat: str | None) -> bool:
    """Whether a child token bound to ``seat`` may see this session.

    ``party`` fits only a party session; a player seat only a per-child session in which that
    seat has a player.
    """
    if seat is None:
        return False
    if seat == PARTY_SEAT:
        return view_mode == VIEW_MODE_PARTY
    return view_mode == VIEW_MODE_PER_CHILD and find_player(state, seat) is not None


def _child_seat(campaign_id: str, session_id: str, player: dict[str, Any]) -> dict[str, Any]:
    name = player.get("name")
    avatar_image_id = player.get("avatar_image_id")
    return {
        "seat": player["seat"],
        # Only character_set writes ``name``; the parent's ``label`` ("Child A") is not shown.
        "name": name if isinstance(name, str) and name else None,
        "avatar_url": (
            image_url(campaign_id, session_id, avatar_image_id)
            if isinstance(avatar_image_id, str) and avatar_image_id
            else None
        ),
    }


def _child_action_set(state: GameState, view_mode: str, seat: str) -> dict[str, Any] | None:
    current = state.action_set
    if current is None:
        return None
    for_seat = current.get("for_seat")
    # Aimed at one seat: only that seat's device (and the shared party screen) shows it.
    if view_mode == VIEW_MODE_PER_CHILD and for_seat is not None and for_seat != seat:
        return None
    picks = current.get("picks")
    my_pick = picks.get(seat) if isinstance(picks, dict) else None
    return {
        "id": current["id"],
        "prompt": current.get("prompt", ""),
        "choices": list(current.get("choices", [])),
        "my_pick": my_pick if isinstance(my_pick, int) else None,
        "quick": current.get("quick") is True,
    }


def build_child_view(
    state: GameState, *, campaign_id: str, session_id: str, view_mode: str, seat: str
) -> dict[str, Any]:
    """The child view for a device bound to ``seat`` (a player seat, or ``party``).

    Pure: reads only ``state`` and its arguments. The caller has already checked that the seat
    fits the session (:func:`seat_fits_view_mode`).
    """
    me: dict[str, Any] | None = None
    party: list[dict[str, Any]] = []
    if view_mode == VIEW_MODE_PARTY:
        party = [_child_seat(campaign_id, session_id, p) for p in state.players]
    else:
        player = find_player(state, seat)
        if player is not None:
            me = _child_seat(campaign_id, session_id, player)
    main_image_id = state.main_image_id
    main_url = None
    if main_image_id:
        main_url = (
            f"/api/files/{campaign_id}/shelf/{main_image_id}"
            if state.main_from_shelf
            else image_url(campaign_id, session_id, main_image_id)
        )
    return {
        "status": state.status,
        "version": state.version,
        "view_mode": view_mode,
        "me": me,
        "party": party,
        "scene_title": state.scene.get("title", ""),
        "main_image_url": main_url,
        "action_set": _child_action_set(state, view_mode, seat),
        "turn": current_turn(state, seat),
    }


def build_parent_view(
    paths: DataPaths,
    state: GameState,
    campaign_id: str,
    session_id: str,
    *,
    saved_characters: list[dict[str, Any]],
    paired_seats: list[str],
) -> dict[str, Any]:
    """The parent view (plan section 6) plus ``paired_seats``: the seats (``party`` included)
    that have a live child token. Suggestions arrive in a later step.

    Blocking (file reads that may retry): call it from a worker thread.
    """
    campaign = read_campaign(paths, campaign_id)
    session = read_session(paths, campaign_id, session_id)
    mode = session_view_mode(session)
    seats = [PARTY_SEAT] if mode == VIEW_MODE_PARTY else [p["seat"] for p in state.players]
    open_avatars = sorted(
        j["seat"] for j in state.jobs.values() if j["purpose"] == "avatar" and j["seat"]
    )
    return {
        "campaign": {"id": campaign_id, "name": campaign.get("name", campaign_id)},
        "session": {
            "id": session_id,
            "name": session.get("name", session_id),
            "options": session.get("options", {}),
        },
        "state": state.to_dict(),
        "rounds": state.rounds,
        "undo_action_set_id": state.undo["action_set"]["id"] if state.undo else None,
        "suggestions": [],
        "story_so_far": campaign.get("story_so_far", ""),
        "saved_characters": saved_characters,
        "paired_seats": sorted(paired_seats),
        "open_avatar_seats": open_avatars,
        "child_views": {
            seat: build_child_view(
                state, campaign_id=campaign_id, session_id=session_id, view_mode=mode, seat=seat
            )
            for seat in seats
        },
    }


__all__ = [
    "CHILD_SEAT_KEYS",
    "CHILD_VIEW_KEYS",
    "VIEW_MODE_PARTY",
    "VIEW_MODE_PER_CHILD",
    "build_child_view",
    "build_parent_view",
    "find_player",
    "image_url",
    "seat_fits_view_mode",
    "session_view_mode",
]
