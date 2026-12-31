"""The frontend's hand-mirrored lists and view types must match the backend exactly, in order."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from dnd.config import REPO_ROOT, WS_PING_INTERVAL_DEFAULT_S
from dnd.game.events import EVENT_TYPES, SUGGESTION_KINDS
from dnd.game.views import CHILD_SEAT_KEYS, CHILD_VIEW_KEYS
from helpers import open_session

TYPES_TS = REPO_ROOT / "frontend" / "src" / "shared" / "types.ts"


def test_child_silence_allows_two_server_ping_intervals() -> None:
    source = (REPO_ROOT / "frontend/src/child/ws.ts").read_text(encoding="utf-8")
    match = re.search(r"const CHILD_SILENCE_MS = ([\d_]+);", source)
    assert match
    assert int(match[1]) >= 2 * WS_PING_INTERVAL_DEFAULT_S * 1000


def _ts_list(name: str) -> tuple[str, ...]:
    text = TYPES_TS.read_text(encoding="utf-8")
    match = re.search(rf"export const {name} = \[(.*?)\] as const;", text, re.DOTALL)
    assert match, f"{name} not found in types.ts"
    return tuple(re.findall(r'"([^"]+)"', match.group(1)))


def test_event_types_match_backend() -> None:
    assert _ts_list("EVENT_TYPES") == EVENT_TYPES


def test_suggestion_kinds_match_backend() -> None:
    assert _ts_list("SUGGESTION_KINDS") == SUGGESTION_KINDS


def _ts_interface_keys(name: str) -> tuple[str, ...]:
    text = TYPES_TS.read_text(encoding="utf-8")
    match = re.search(rf"export interface {name} \{{(.*?)\n\}}", text, re.DOTALL)
    assert match, f"interface {name} not found in types.ts"
    return tuple(re.findall(r"^  (\w+)\??:", match.group(1), re.MULTILINE))


def test_child_view_type_matches_backend() -> None:
    assert _ts_interface_keys("ChildView") == CHILD_VIEW_KEYS
    assert _ts_interface_keys("ChildSeat") == CHILD_SEAT_KEYS


def test_parent_view_types_match_backend(client: TestClient) -> None:
    """The parent view as ``build_parent_view`` returns it for a real playing session with an
    action set on screen, against ``ParentView``, ``GameState``, ``ParentActionSet`` and
    ``Player``."""
    _, sid = open_session(client, players=("Child A", "Child B"))
    assert client.post(f"/api/sessions/{sid}/start").status_code == 200
    shown = client.post(
        f"/api/sessions/{sid}/action-sets",
        json={"prompt": "Go?", "choices": ["Yes", "No"], "quick": True},
    )
    assert shown.status_code == 201, shown.text
    view = client.get("/api/sessions/current").json()
    state = view["state"]
    assert _ts_interface_keys("ParentView") == tuple(view)
    assert _ts_interface_keys("ParentActionSet") == tuple(state["action_set"])
    assert _ts_interface_keys("Player") == tuple(state["players"][0])
    # GameState mirrors only the fields the pages use so far; each must exist in the backend.
    assert set(_ts_interface_keys("GameState")) <= set(state)
