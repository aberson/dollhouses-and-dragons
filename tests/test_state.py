"""The pure state fold, the one type list, and rebuilding from the file."""

from __future__ import annotations

import ast
import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest

from dnd.game import engine as engine_module
from dnd.game import events as events_module
from dnd.game import state as state_module
from dnd.game.engine import Engine
from dnd.game.events import EVENT_TYPES, SUGGESTION_KINDS, Event, event_from_record
from dnd.game.state import apply, fold
from dnd.storage import eventlog as eventlog_module
from dnd.storage.campaigns import create_campaign
from dnd.storage.sessions import SessionOptions

NOW = "2026-01-01T00:00:00.000Z"

# One script that uses every event type at least once.
SCRIPT: list[tuple[str, dict[str, Any]]] = [
    ("player_added", {"seat": "p1", "label": "Child A"}),
    ("player_added", {"seat": "p2", "label": "Child B"}),
    ("character_set", {"seat": "p1", "character_id": "mr-black", "name": "Mr. Black"}),
    ("image_requested", {"job_id": "job-4", "purpose": "avatar", "seat": "p1", "prompt": "cat"}),
    ("image_ready", {"job_id": "job-4", "image_id": "img-aaaaaaaaaaaa.jpg"}),
    ("image_approved", {"image_id": "img-aaaaaaaaaaaa.jpg"}),
    (
        "avatar_approved",
        {"seat": "p1", "character_id": "mr-black", "image_id": "img-aaaaaaaaaaaa.jpg"},
    ),
    ("session_started", {}),
    ("suggestion_offered", {"suggestion": {"kind": "scene", "title": "Cave", "detail": "Dark"}}),
    ("suggestion_approved", {"suggestion_id": "sug-9"}),
    ("scene_set", {"title": "Cave", "detail": "A friendly cave"}),
    ("activity_set", {"title": "Find the key", "detail": "Under a rock"}),
    ("npc_added", {"name": "Owl", "detail": "Wise"}),
    ("npc_added", {"name": "Fox", "detail": "Quick"}),
    ("npc_removed", {"name": "Fox"}),
    ("enemy_added", {"name": "Goose", "detail": "Honks"}),
    ("enemy_added", {"name": "Slime", "detail": "Wobbly"}),
    ("enemy_removed", {"name": "Slime"}),
    ("image_requested", {"job_id": "job-19", "purpose": "scene", "prompt": "cave"}),
    ("image_ready", {"job_id": "job-19", "image_id": "img-bbbbbbbbbbbb.jpg"}),
    ("image_approved", {"image_id": "img-bbbbbbbbbbbb.jpg"}),
    ("image_requested", {"job_id": "job-22", "purpose": "scene", "prompt": "cave 2"}),
    ("image_ready", {"job_id": "job-22", "image_id": "img-cccccccccccc.jpg"}),
    ("image_rejected", {"image_id": "img-cccccccccccc.jpg"}),
    ("image_requested", {"job_id": "job-25", "purpose": "scene", "prompt": "cave 3"}),
    ("image_failed", {"job_id": "job-25", "reason": "timeout"}),
    ("image_requested", {"job_id": "job-27", "purpose": "scene", "prompt": "cave 4"}),
    ("image_requested", {"job_id": "job-28", "purpose": "scene", "prompt": "cave 5"}),
    ("image_ready", {"job_id": "job-28", "image_id": "img-dddddddddddd.jpg"}),
    ("steer_note", {"text": "the goose is friendly"}),
    ("action_set_shown", {"prompt": "What now?", "choices": ["Run", "Hide", "Sing"]}),
    ("action_picked", {"action_set_id": "act-31", "seat": "p1", "choice_index": 2}),
    ("action_picked", {"action_set_id": "act-31", "seat": "p2", "choice_index": 0}),
    ("action_picked", {"action_set_id": "act-99", "seat": "p2", "choice_index": 1}),
    ("action_picked", {"action_set_id": "act-31", "seat": "p2", "choice_index": 7}),
    ("action_resolved", {"action_set_id": "act-31", "outcome": "They sing"}),
    ("action_set_shown", {"prompt": "Which door?", "choices": ["Red", "Blue"], "for_seat": "p2"}),
    ("action_picked", {"action_set_id": "act-37", "seat": "p2", "choice_index": 1}),
    ("encounter_started", {"order": [{"kind": "seat", "id": "p1"}]}),
    ("turn_advanced", {"index": 0}),
    ("encounter_ended", {}),
    ("shelf_image_shown", {"shelf_id": "img-bbbbbbbbbbbb.jpg"}),
    ("action_reopened", {"action_set_id": "act-31"}),
    ("suggestion_dismissed", {"suggestion_id": "sug-1"}),
]

EXPECTED_DICT: dict[str, Any] = {
    "status": "playing",
    "version": 44,
    "encounter": None,
    "players": [
        {
            "seat": "p1",
            "label": "Child A",
            "character_id": "mr-black",
            "name": "Mr. Black",
            "avatar_image_id": "img-aaaaaaaaaaaa.jpg",
        },
        {
            "seat": "p2",
            "label": "Child B",
            "character_id": None,
            "name": None,
            "avatar_image_id": None,
        },
    ],
    "scene": {"title": "Cave", "detail": "A friendly cave"},
    "activity": {"title": "Find the key", "detail": "Under a rock"},
    "npcs": [{"name": "Owl", "detail": "Wise"}],
    "enemies": [{"name": "Goose", "detail": "Honks"}],
    "main_image_id": "img-bbbbbbbbbbbb.jpg",
    "pending_images": [
        {
            "image_id": "img-dddddddddddd.jpg",
            "purpose": "scene",
            "seat": None,
            "title": "Cave",
            "origin": "parent",
            "requested_at": NOW,
        }
    ],
    "action_set": {
        "id": "act-37",
        "prompt": "Which door?",
        "choices": ["Red", "Blue"],
        "for_seat": "p2",
        "picks": {"p2": 1},
    },
    "steer_notes": ["the goose is friendly"],
    "open_jobs": ["job-27"],
    "jobs": [
        {
            "job_id": "job-27",
            "purpose": "scene",
            "seat": None,
            "title": "Cave",
            "origin": "parent",
            "requested_at": NOW,
        }
    ],
}


def _events(script: list[tuple[str, dict[str, Any]]] = SCRIPT) -> list[Event]:
    return [
        Event(seq=i + 1, ts=NOW, type=t, data=copy.deepcopy(d)) for i, (t, d) in enumerate(script)
    ]


# --- C15: one list, imported everywhere ----------------------------------------------------------


def test_c15_lists_are_imported_not_copied() -> None:
    assert state_module.EVENT_TYPES is events_module.EVENT_TYPES
    # The writer checks types through the events module's own helper, not a private copy.
    assert engine_module.is_event_type is events_module.is_event_type
    assert engine_module.SUGGESTION_KINDS is events_module.SUGGESTION_KINDS


def test_c15_lists_are_defined_only_in_events_module() -> None:
    src = Path(events_module.__file__).resolve().parents[1]
    owners: dict[str, list[str]] = {"EVENT_TYPES": [], "SUGGESTION_KINDS": []}
    for file in src.rglob("*.py"):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id in owners:
                    owners[target.id].append(file.name)
    assert owners == {"EVENT_TYPES": ["events.py"], "SUGGESTION_KINDS": ["events.py"]}


def test_c15_lists_have_no_duplicates() -> None:
    assert len(set(EVENT_TYPES)) == len(EVENT_TYPES)
    assert len(set(SUGGESTION_KINDS)) == len(SUGGESTION_KINDS)


# --- C11: the fold -------------------------------------------------------------------------------


def test_c11_fold_handles_every_event_type() -> None:
    assert set(state_module.HANDLERS) == set(EVENT_TYPES)
    assert {t for t, _ in SCRIPT} == set(EVENT_TYPES) - {"session_ended"}
    for event_type in EVENT_TYPES:
        fold([Event(seq=1, ts=NOW, type=event_type, data={})])  # empty data never crashes


def test_c11_fold_produces_section_3_shape() -> None:
    state = fold(_events())
    assert state.to_dict() == EXPECTED_DICT
    assert set(state.jobs) == {"job-27"}
    assert state.to_dict()["jobs"] == EXPECTED_DICT["jobs"]


def test_c11_initial_state() -> None:
    assert fold([]).to_dict() == {
        "status": "lobby",
        "version": 0,
        "encounter": None,
        "players": [],
        "scene": {"title": "", "detail": ""},
        "activity": {"title": "", "detail": ""},
        "npcs": [],
        "enemies": [],
        "main_image_id": None,
        "pending_images": [],
        "action_set": None,
        "steer_notes": [],
        "open_jobs": [],
        "jobs": [],
    }


@pytest.mark.parametrize(
    "kind,data",
    [
        ("action_set_shown", {"prompt": "Again?", "choices": ["Go", "Wait"]}),
        ("turn_advanced", {"index": 0, "manual": True}),
        ("encounter_started", {"order": [{"kind": "seat", "id": "p1"}]}),
        ("encounter_ended", {}),
        ("player_added", {"seat": "p2", "label": "Child B"}),
        ("enemy_added", {"name": "Zulven"}),
        ("enemy_removed", {"name": "Zulven"}),
        ("session_ended", {}),
    ],
)
def test_changes_invalidate_undo_even_on_a_one_seat_turn(kind: str, data: dict[str, Any]) -> None:
    script = [
        ("player_added", {"seat": "p1", "label": "Child A"}),
        ("session_started", {}),
        ("encounter_started", {"order": [{"kind": "seat", "id": "p1"}]}),
        ("action_set_shown", {"prompt": "Go?", "choices": ["Go", "Wait"]}),
        ("action_resolved", {"action_set_id": "act-4", "outcome": "Go", "next_turn_index": 0}),
    ]
    before = fold(_events(script))
    assert before.undo is not None
    assert apply(before, Event(6, NOW, kind, data)).undo is None


def test_rounds_retain_the_last_ten_including_older_resolution_events() -> None:
    script: list[tuple[str, dict[str, Any]]] = []
    for number in range(12):
        script.append(("action_set_shown", {"prompt": str(number), "choices": ["Hop", "Hum"]}))
        script.append(
            ("action_resolved", {"action_set_id": f"act-{len(script)}", "outcome": "Hop"})
        )
    rounds = fold(_events(script)).rounds
    assert [r["prompt"] for r in rounds] == ["11", "10", "9", "8", "7", "6", "5", "4", "3", "2"]
    assert rounds[0]["result"] == "resolved"
    assert rounds[0]["outcome"] == "Hop"


def test_session_ended_clears_buttons() -> None:
    script: list[tuple[str, dict[str, Any]]] = [
        ("player_added", {"seat": "p1", "label": "Child A"}),
        ("session_started", {}),
        ("action_set_shown", {"prompt": "Go?", "choices": ["Go", "Wait"]}),
        ("session_ended", {}),
    ]
    assert fold(_events(script[:-1])).action_set is not None
    assert fold(_events(script)).action_set is None


def test_c11_session_ended_and_unknown_references() -> None:
    script: list[tuple[str, dict[str, Any]]] = [
        ("character_set", {"seat": "p5", "character_id": "x", "name": "X"}),
        ("image_ready", {"job_id": "job-77", "image_id": "img-eeeeeeeeeeee.jpg"}),
        ("image_approved", {"image_id": "img-ffffffffffff.jpg"}),
        ("action_picked", {"action_set_id": "act-1", "seat": "p1", "choice_index": 0}),
        ("player_added", {"seat": "p1", "label": "Child A"}),
        ("player_added", {"seat": "p1", "label": "Duplicate"}),
        ("session_ended", {}),
    ]
    state = fold(_events(script))
    assert state.status == "ended"
    assert state.pending_images == []
    assert state.main_image_id is None
    assert [p["label"] for p in state.players] == ["Child A"]


def test_c11_a_pick_for_a_replaced_action_set_is_ignored() -> None:
    script: list[tuple[str, dict[str, Any]]] = [
        ("action_set_shown", {"prompt": "First?", "choices": ["A", "B"]}),
        ("action_set_shown", {"prompt": "Second?", "choices": ["C", "D"]}),
        # A pick for act-1, which is no longer on screen (an old log or another producer).
        ("action_picked", {"action_set_id": "act-1", "seat": "p1", "choice_index": 0}),
    ]
    state = fold(_events(script))
    assert state.action_set is not None
    assert state.action_set["id"] == "act-2"
    assert state.action_set["picks"] == {}


def test_c11_fold_is_pure_and_does_not_mutate_inputs() -> None:
    events = _events()
    snapshot = copy.deepcopy(events)
    start = fold(events[:10])
    start_copy = copy.deepcopy(start)
    a = fold(events[10:], start)
    b = fold(events[10:], start)
    assert a == b
    assert start == start_copy
    assert events == snapshot
    one = apply(start, events[10])
    assert start == start_copy and one.version == 11


def test_c11_unknown_type_rejected_by_fold() -> None:
    with pytest.raises(ValueError):
        fold([Event(seq=1, ts=NOW, type="bogus", data={})])


def test_c11_rebuild_from_file_equals_in_memory(paths) -> None:
    engine = Engine(paths, clock=lambda: NOW)
    cid = create_campaign(engine.paths, "Adventure 1", NOW)["id"]
    options = SessionOptions(whisper=False, players=2, view_mode="party")
    sid = asyncio.run(engine.create_session(cid, "One", options))["id"]

    async def play() -> None:
        for event_type, data in SCRIPT:
            await engine.append(cid, sid, event_type, data)

    asyncio.run(play())
    in_memory = engine.state(cid, sid)
    rebuilt = engine.rebuild_state(cid, sid)
    assert rebuilt == in_memory
    assert rebuilt.to_dict() == EXPECTED_DICT
    # A brand-new engine (a restart) loads the same state; job-27 is then recovered as failed.
    fresh = Engine(engine.paths, clock=engine.clock)
    reloaded = fresh.open_session(cid, sid)
    assert reloaded.recovered_jobs == ["job-27"]
    assert reloaded.state.open_jobs == []
    assert fresh.rebuild_state(cid, sid) == reloaded.state


# --- event record shape --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "record",
    [
        [],
        {"seq": 1, "ts": NOW, "type": "steer_note"},
        {"seq": 1, "ts": NOW, "type": "steer_note", "data": {}, "extra": 1},
        {"seq": 0, "ts": NOW, "type": "steer_note", "data": {}},
        {"seq": True, "ts": NOW, "type": "steer_note", "data": {}},
        {"seq": "1", "ts": NOW, "type": "steer_note", "data": {}},
        {"seq": 1, "ts": "", "type": "steer_note", "data": {}},
        {"seq": 1, "ts": NOW, "type": "nope", "data": {}},
        {"seq": 1, "ts": NOW, "type": "steer_note", "data": []},
    ],
)
def test_event_record_shape_is_checked(record: Any) -> None:
    with pytest.raises(ValueError):
        event_from_record(record)


def test_encoded_event_is_one_line() -> None:
    line = eventlog_module.encode_event(
        Event(seq=1, ts=NOW, type="steer_note", data={"text": "a\nb\r\u2028\u2029"})
    )
    assert line.count(b"\n") == 1 and line.endswith(b"\n")
    assert b"\r" not in line
