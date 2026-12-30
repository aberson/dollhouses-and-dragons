"""The frontend's hand-mirrored lists and view types must match the backend exactly, in order."""

from __future__ import annotations

import re

from dnd.config import REPO_ROOT
from dnd.game.events import EVENT_TYPES, SUGGESTION_KINDS
from dnd.game.views import CHILD_SEAT_KEYS, CHILD_VIEW_KEYS

TYPES_TS = REPO_ROOT / "frontend" / "src" / "shared" / "types.ts"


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
