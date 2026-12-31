"""Storage: ids, paths, campaign and session folders, the event log and the single writer."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from dnd.core.errors import (
    CampaignNotFoundError,
    EventLogCorruptError,
    InvalidEventError,
    InvalidIdError,
    InvalidNameError,
    PathOutsideDataError,
    SessionAlreadyOpenError,
    SessionEndedError,
)
from dnd.game import engine as engine_module
from dnd.game import state as state_module
from dnd.game.engine import Engine
from dnd.storage import atomic
from dnd.storage import paths as paths_module
from dnd.storage.campaigns import (
    campaign_id_for,
    character_id_for,
    create_campaign,
    read_campaign,
)
from dnd.storage.eventlog import BAD_TAIL_SUFFIX, encode_event, read_event_log
from dnd.storage.paths import DataPaths, resolve_inside
from dnd.storage.sessions import (
    SessionOptions,
    create_session_files,
    find_open_sessions,
    read_session,
)

NOW = "2026-01-01T00:00:00.000Z"


def _options(**overrides: Any) -> SessionOptions:
    base: dict[str, Any] = {"whisper": False, "players": 2, "view_mode": "party"}
    base.update(overrides)
    return SessionOptions.model_validate(base)


def _new_session(engine: Engine, name: str = "Adventure 1") -> tuple[str, str]:
    campaign = create_campaign(engine.paths, name, NOW)
    record = asyncio.run(engine.create_session(campaign["id"], "First", _options()))
    return campaign["id"], record["id"]


def _lines(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.split("\n") if line != ""]


# --- C1, C2, C3: campaign and character ids ------------------------------------------------------


def test_c1_campaign_name_slugifies() -> None:
    assert campaign_id_for("Adventure 1") == "adventure-1"
    assert campaign_id_for("  The Big   Castle! ") == "the-big-castle"
    assert campaign_id_for("Café Énorme") == "cafe-enorme"


@pytest.mark.parametrize("name", ["🐉🐉", "!!!", "---", "???", "🙂 ✨"])
def test_c2_empty_slug_gets_fallback_ids(name: str, paths: DataPaths) -> None:
    assert campaign_id_for(name) == "campaign"
    assert character_id_for(name) == "character"
    record = create_campaign(paths, name, NOW)
    assert record["id"] == "campaign"
    assert record["name"] == name


def test_c2_long_names_stay_within_id_pattern() -> None:
    cid = campaign_id_for("x" * 300)
    assert paths_module.CAMPAIGN_ID_RE.fullmatch(cid)
    assert len(cid) <= paths_module.MAX_SLUG_LENGTH


def test_c3_collisions_append_suffix_and_never_overwrite(paths: DataPaths) -> None:
    first = create_campaign(paths, "Adventure 1", NOW)
    marker = paths.campaign_dir(first["id"]) / "marker.txt"
    marker.write_text("keep me", encoding="utf-8")
    second = create_campaign(paths, "Adventure 1", NOW)
    third = create_campaign(paths, "adventure-1", NOW)
    assert [first["id"], second["id"], third["id"]] == [
        "adventure-1",
        "adventure-1-2",
        "adventure-1-3",
    ]
    assert marker.read_text(encoding="utf-8") == "keep me"
    assert read_campaign(paths, "adventure-1")["name"] == "Adventure 1"


def test_c3_simultaneous_creates_get_distinct_ids(paths: DataPaths) -> None:
    barrier = threading.Barrier(8)
    ids: list[str] = []

    def create() -> None:
        barrier.wait(5)
        ids.append(create_campaign(paths, "Dragons", NOW)["id"])

    threads = [threading.Thread(target=create) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert sorted(ids) == sorted(["dragons"] + [f"dragons-{n}" for n in range(2, 9)])
    assert all(read_campaign(paths, cid)["id"] == cid for cid in ids)


def test_c3_existing_folder_without_record_is_not_reused(paths: DataPaths) -> None:
    paths.campaigns_dir.mkdir(parents=True)
    (paths.campaigns_dir / "dragons").mkdir()
    record = create_campaign(paths, "Dragons", NOW)
    assert record["id"] == "dragons-2"


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_campaign_name_must_be_present_and_bounded(name: str, paths: DataPaths) -> None:
    with pytest.raises(InvalidNameError):
        create_campaign(paths, name, NOW)


# --- C4: session ids -----------------------------------------------------------------------------


def test_c4_session_ids_are_sequential_within_campaign(paths: DataPaths) -> None:
    cid = create_campaign(paths, "Adventure 1", NOW)["id"]
    other = create_campaign(paths, "Other", NOW)["id"]
    s1 = create_session_files(paths, cid, "One", _options(), NOW)
    s2 = create_session_files(paths, cid, "Two", _options(), NOW)
    o1 = create_session_files(paths, other, "One", _options(), NOW)
    assert (s1["id"], s2["id"], o1["id"]) == ("session-001", "session-002", "session-001")
    # Assigned from existing sessions: a gap left by a removed folder is not refilled.
    (paths.sessions_dir(cid) / "session-007").mkdir()
    assert create_session_files(paths, cid, "Three", _options(), NOW)["id"] == "session-008"
    index = [s["id"] for s in read_campaign(paths, cid)["sessions"]]
    assert index == ["session-001", "session-002", "session-008"]


def test_c4_session_id_bounds() -> None:
    assert paths_module.session_id_for(1) == "session-001"
    assert paths_module.session_id_for(999) == "session-999"
    for bad in (0, 1000, -1):
        with pytest.raises(InvalidIdError):
            paths_module.session_id_for(bad)


def test_session_in_unknown_campaign_is_refused(paths: DataPaths) -> None:
    with pytest.raises(CampaignNotFoundError):
        create_session_files(paths, "nope", "One", _options(), NOW)


# --- C5: id patterns -----------------------------------------------------------------------------

BAD_IDS = [
    "",
    "..",
    "../x",
    "a/b",
    "a\\b",
    "C:",
    "C:\\Windows",
    "/etc",
    "Upper",
    "with space",
    "trailing-",
    "-leading",
    "double--dash",
    "x" * 65,
    "ok\x00",
    "café",
]


def test_c5_campaign_and_character_ids_share_one_pattern() -> None:
    assert paths_module.CAMPAIGN_ID_RE is paths_module.SLUG_ID_RE
    assert paths_module.CHARACTER_ID_RE is paths_module.SLUG_ID_RE


@pytest.mark.parametrize("bad", BAD_IDS)
def test_c5_slug_ids_refuse_bad_values(bad: str) -> None:
    with pytest.raises(InvalidIdError) as info:
        paths_module.validate_campaign_id(bad)
    assert info.value.code == "invalid_id"


@pytest.mark.parametrize(
    ("validator", "good", "bad"),
    [
        (
            "validate_session_id",
            ["session-001", "session-999"],
            [
                "session-000",
                "session-1",
                "session-1000",
                "Session-001",
                "session-001/..",
                "session-0a1",
            ],
        ),
        ("validate_seat", ["p1", "p8"], ["p0", "p9", "p10", "party", "P1", "p1 "]),
        ("validate_pick_seat", ["p1", "party"], ["parties", "p9", ""]),
        ("validate_suggestion_id", ["sug-1", "sug-57"], ["sug-0", "sug-", "sug-01", "sug-x"]),
        ("validate_action_set_id", ["act-61"], ["act-0", "act--1", "act-61a"]),
        ("validate_job_id", ["job-73"], ["job-0", "job-", "job-7 3"]),
        (
            "validate_image_id",
            ["img-3fa9c2d1b07e.jpg"],
            [
                "img-3fa9c2d1b07e.png",
                "img-3FA9C2D1B07E.jpg",
                "img-3fa9c2d1b07.jpg",
                "../img-3fa9c2d1b07e.jpg",
            ],
        ),
    ],
)
def test_c5_other_id_patterns(validator: str, good: list[str], bad: list[str]) -> None:
    check = getattr(paths_module, validator)
    for value in good:
        assert check(value) == value
    for value in bad:
        with pytest.raises(InvalidIdError):
            check(value)


@pytest.mark.parametrize("bad", [None, 1, ["a"], b"abc"])
def test_c5_non_string_ids_are_refused(bad: object) -> None:
    with pytest.raises(InvalidIdError):
        paths_module.validate_campaign_id(bad)


def test_c5_bad_id_refused_before_filesystem_access(
    paths: DataPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    touched: list[str] = []
    real_resolve = Path.resolve

    def spy(self: Path, strict: bool = False) -> Path:
        touched.append(str(self))
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", spy)
    with pytest.raises(InvalidIdError):
        paths.campaign_dir("../escape")
    with pytest.raises(InvalidIdError):
        paths.session_file("ok", "session-1/../../x")
    with pytest.raises(InvalidIdError):
        read_session(paths, "ok", "..")
    assert touched == []


# --- C6: inside the data directory ---------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        "../outside",
        "campaigns/../../outside",
        "..\\outside",
        "campaigns\\..\\..\\x",
        "/etc/passwd",
        "\\Windows\\System32",
        "C:\\Windows",
        "C:relative",
        "c:/x",
        "\\\\server\\share\\x",
        "",
        "a\x00b",
    ],
)
def test_c6_paths_outside_data_are_refused(bad: str, data_dir: Path) -> None:
    with pytest.raises(PathOutsideDataError) as info:
        resolve_inside(data_dir, bad)
    assert info.value.code == "path_outside_data"


def test_c6_absolute_path_object_refused(data_dir: Path, tmp_path: Path) -> None:
    with pytest.raises(PathOutsideDataError):
        resolve_inside(data_dir, tmp_path / "elsewhere")


def test_c6_inside_paths_are_allowed(data_dir: Path) -> None:
    assert resolve_inside(data_dir, "campaigns/a") == (data_dir / "campaigns" / "a").resolve()


def test_c6_resolve_inside_is_the_only_inside_check(data_dir: Path) -> None:
    # The unused ensure_inside duplicate is gone; resolve_inside is the one
    # implementation (DataPaths and the frontend asset route both use it).
    assert not hasattr(paths_module, "ensure_inside")
    with pytest.raises(PathOutsideDataError):
        resolve_inside(data_dir, "../sibling")


def test_c6_symlink_escape_is_refused(data_dir: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    link = data_dir / "campaigns"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        # Windows without the symlink privilege: a directory junction escapes the same way.
        try:
            import _winapi

            _winapi.CreateJunction(str(outside), str(link))  # type: ignore[attr-defined]
        except (ImportError, AttributeError, OSError):
            pytest.skip("creating symlinks or junctions is not permitted here")
    with pytest.raises(PathOutsideDataError):
        resolve_inside(data_dir, "campaigns/x")
    with pytest.raises(PathOutsideDataError):
        DataPaths(data_dir).campaign_dir("x")


# --- C7: appending events ------------------------------------------------------------------------


def test_c7_append_writes_one_json_line_per_event(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    events_path = engine.paths.events_file(cid, sid)
    assert events_path.read_bytes() == b""
    first = asyncio.run(engine.append(cid, sid, "scene_set", {"title": "Castle", "detail": "Big"}))
    second = asyncio.run(engine.append(cid, sid, "steer_note", {"text": "line\nbreak \u2028 ok"}))
    assert (first.seq, second.seq) == (1, 2)
    raw = events_path.read_bytes()
    assert raw.count(b"\n") == 2 and raw.endswith(b"\n")
    assert len(raw.decode("utf-8").splitlines()) == 2  # no raw U+2028 to split a record
    lines = _lines(events_path)
    assert [set(line) for line in lines] == [{"seq", "ts", "type", "data"}] * 2
    assert lines[0] == {
        "seq": 1,
        "ts": first.ts,
        "type": "scene_set",
        "data": {"title": "Castle", "detail": "Big"},
    }
    assert lines[1]["data"]["text"] == "line\nbreak \u2028 ok"


@pytest.mark.parametrize("bad_type", ["not_a_type", "", "SCENE_SET", None, 3])
def test_c7_unknown_event_type_refused(engine: Engine, bad_type: Any) -> None:
    cid, sid = _new_session(engine)
    with pytest.raises(InvalidEventError) as info:
        asyncio.run(engine.append(cid, sid, bad_type, {}))
    assert info.value.code == "invalid_event"
    assert engine.paths.events_file(cid, sid).read_bytes() == b""


@pytest.mark.parametrize("bad_data", [None, [], "text", 1, {"x": {1, 2}}, {"x": float("nan")}])
def test_c7_non_object_or_unserialisable_data_refused(engine: Engine, bad_data: Any) -> None:
    cid, sid = _new_session(engine)
    with pytest.raises(InvalidEventError):
        asyncio.run(engine.append(cid, sid, "steer_note", bad_data))
    assert engine.paths.events_file(cid, sid).read_bytes() == b""


def test_c7_suggestion_kind_must_be_in_kind_list(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    with pytest.raises(InvalidEventError):
        asyncio.run(
            engine.append(cid, sid, "suggestion_offered", {"suggestion": {"kind": "monster"}})
        )
    event = asyncio.run(
        engine.append(cid, sid, "suggestion_offered", {"suggestion": {"kind": "enemy"}})
    )
    assert event.seq == 1


def test_c7_caller_mutation_does_not_change_history(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    data: dict[str, Any] = {"title": "A", "detail": ""}
    asyncio.run(engine.append(cid, sid, "scene_set", data))
    data["title"] = "changed"
    assert engine.state(cid, sid).scene["title"] == "A"


def test_c7_appends_refused_after_session_ended(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    asyncio.run(engine.append(cid, sid, "session_ended", {}))
    with pytest.raises(SessionEndedError):
        asyncio.run(engine.append(cid, sid, "steer_note", {"text": "late"}))
    assert len(_lines(engine.paths.events_file(cid, sid))) == 1


# --- C8: concurrent appends through the single locked writer -------------------------------------


def test_c8_fifty_concurrent_appends_are_gap_free(engine: Engine) -> None:
    cid, sid = _new_session(engine)

    async def run() -> list[int]:
        events = await asyncio.gather(
            *(engine.append(cid, sid, "steer_note", {"text": f"n{i}"}) for i in range(50))
        )
        return [e.seq for e in events]

    seqs = asyncio.run(run())
    assert sorted(seqs) == list(range(1, 51))
    file_seqs = [line["seq"] for line in _lines(engine.paths.events_file(cid, sid))]
    assert file_seqs == list(range(1, 51))
    assert engine.state(cid, sid).version == 50
    assert engine.rebuild_state(cid, sid) == engine.state(cid, sid)


# --- C9: truncated last line ---------------------------------------------------------------------


def _write_raw_events(path: Path, records: list[dict[str, Any]], tail: bytes = b"") -> None:
    body = b"".join(json.dumps(r).encode() + b"\n" for r in records)
    path.write_bytes(body + tail)


def _rec(seq: int, event_type: str = "steer_note", **data: Any) -> dict[str, Any]:
    return {"seq": seq, "ts": NOW, "type": event_type, "data": data or {"text": f"t{seq}"}}


@pytest.mark.parametrize(
    "tail",
    [
        b'{"seq": 4, "ts": "2026',
        b"\xff\xfe garbage",
        b'{"seq": 4, "ts": "x", "type": "bogus", "data": {}}\n',
        b'{"seq": 2, "ts": "x", "type": "steer_note", "data": {}}\n',
    ],
    ids=["truncated-json", "invalid-utf8", "unknown-type", "seq-not-increasing"],
)
def test_c9_bad_last_line_is_skipped_and_reported(engine: Engine, tail: bytes) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    _write_raw_events(path, [_rec(1), _rec(2), _rec(3)], tail)
    engine.forget(cid, sid)

    load = read_event_log(path)
    assert [e.seq for e in load.events] == [1, 2, 3]
    assert len(load.skipped) == 1 and load.skipped[0].line_number == 4

    handle = engine.open_session(cid, sid)
    assert handle.skipped and handle.last_seq == 3
    assert path.with_name(path.name + BAD_TAIL_SUFFIX).read_bytes().startswith(tail.rstrip(b"\n"))
    event = asyncio.run(engine.append(cid, sid, "steer_note", {"text": "next"}))
    assert event.seq == 4
    assert [line["seq"] for line in _lines(path)] == [1, 2, 3, 4]
    assert read_event_log(path).skipped == []


def test_c9_valid_last_line_without_newline_is_kept(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    path.write_bytes(json.dumps(_rec(1)).encode() + b"\n" + json.dumps(_rec(2)).encode())
    engine.forget(cid, sid)
    assert [e.seq for e in read_event_log(path).events] == [1, 2]
    asyncio.run(engine.append(cid, sid, "steer_note", {"text": "three"}))
    assert [line["seq"] for line in _lines(path)] == [1, 2, 3]


def test_c9_only_line_truncated(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    path.write_bytes(b'{"seq": 1, "ts"')
    engine.forget(cid, sid)
    assert engine.open_session(cid, sid).last_seq == 0
    assert asyncio.run(engine.append(cid, sid, "steer_note", {"text": "a"})).seq == 1
    assert path.read_bytes().count(b"\n") == 1


def test_c9_bad_middle_line_is_corruption_not_skipped(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    path.write_bytes(
        json.dumps(_rec(1)).encode() + b"\n{broken\n" + json.dumps(_rec(3)).encode() + b"\n"
    )
    engine.forget(cid, sid)
    with pytest.raises(EventLogCorruptError):
        read_event_log(path)
    with pytest.raises(EventLogCorruptError):
        engine.open_session(cid, sid)


# --- C10: restart recovery -----------------------------------------------------------------------


def test_c10_unfinished_image_request_becomes_failed_on_load(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    _write_raw_events(
        path,
        [
            _rec(1, "image_requested", job_id="job-1", purpose="scene", prompt="a castle"),
            _rec(2, "image_requested", job_id="job-2", purpose="avatar", seat="p1", prompt="x"),
            _rec(3, "image_ready", job_id="job-2", image_id="img-3fa9c2d1b07e.jpg"),
            _rec(4, "image_requested", job_id="job-4", purpose="scene", prompt="b"),
            _rec(5, "image_failed", job_id="job-4", reason="timeout"),
        ],
    )
    engine.forget(cid, sid)
    handle = engine.open_session(cid, sid)
    assert handle.recovered_jobs == ["job-1"]
    lines = _lines(path)
    assert lines[-1]["seq"] == 6
    assert lines[-1]["type"] == "image_failed"
    assert lines[-1]["data"] == {"job_id": "job-1", "reason": "restart"}
    assert handle.state.open_jobs == []
    assert handle.state.pending_images == [
        {
            "image_id": "img-3fa9c2d1b07e.jpg",
            "purpose": "avatar",
            "seat": "p1",
            "title": "Avatar",
            "requested_at": NOW,
            "origin": "parent",
        }
    ]
    # A second load (a second restart) finds nothing left to recover.
    fresh = Engine(engine.paths, clock=engine.clock)
    assert fresh.open_session(cid, sid).recovered_jobs == []
    assert len(_lines(path)) == 6


def _overlapping_loads(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[dict[str, Any]], list[Any]]:
    """Load a session needing recovery three ways at once: the log's lines and the results."""
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    _write_raw_events(
        path, [_rec(1, "image_requested", job_id="job-1", purpose="scene", prompt="a castle")]
    )
    fresh = Engine(engine.paths, clock=engine.clock)
    real_read_session = engine_module.read_session

    def slow_read_session(*args: Any) -> Any:
        time.sleep(0.2)  # every loader is inside a load before any of them writes
        return real_read_session(*args)

    monkeypatch.setattr(engine_module, "read_session", slow_read_session)

    async def overlap() -> list[Any]:
        return list(
            await asyncio.gather(
                fresh.load(cid, sid),
                asyncio.to_thread(fresh.open_session, cid, sid),
                asyncio.to_thread(fresh.state, cid, sid),
            )
        )

    results = asyncio.run(overlap())
    return _lines(path), results


def test_c10_overlapping_loads_write_one_recovery_event(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines, (handle, other, state) = _overlapping_loads(engine, monkeypatch)
    assert [line["type"] for line in lines] == ["image_requested", "image_failed"]
    assert [line["seq"] for line in lines] == [1, 2]
    assert other is handle
    assert state == handle.state
    assert handle.recovered_jobs == ["job-1"]


def test_c10_anchor_without_the_load_guard_recovery_is_duplicated(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Proves the test above can fail: a fresh lock per call is no guard at all.
    monkeypatch.setattr(Engine, "_load_guard", lambda self, key: threading.Lock())
    lines, _ = _overlapping_loads(engine, monkeypatch)
    assert [line["type"] for line in lines].count("image_failed") > 1


def test_c10_ended_session_gets_no_recovery_events(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    _write_raw_events(
        path,
        [
            _rec(1, "image_requested", job_id="job-1", purpose="scene", prompt="x"),
            _rec(2, "session_ended"),
        ],
    )
    engine.forget(cid, sid)
    engine.open_session(cid, sid)
    assert [line["type"] for line in _lines(path)] == ["image_requested", "session_ended"]


# --- C12: one open session -----------------------------------------------------------------------


def test_c12_second_open_session_refused_across_campaigns(engine: Engine) -> None:
    cid, sid = _new_session(engine, "Adventure 1")
    other = create_campaign(engine.paths, "Other", NOW)["id"]
    with pytest.raises(SessionAlreadyOpenError) as info:
        asyncio.run(engine.create_session(other, "Second", _options()))
    assert info.value.code == "session_already_open"
    with pytest.raises(SessionAlreadyOpenError):
        asyncio.run(engine.create_session(cid, "Second", _options()))
    assert not (engine.paths.sessions_dir(other) / "session-001").exists()
    assert engine.current_session() == (cid, sid)


def test_c12_new_session_allowed_after_previous_ended(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    asyncio.run(engine.append(cid, sid, "session_ended", {}))
    assert engine.current_session() is None
    assert asyncio.run(engine.create_session(cid, "Two", _options()))["id"] == "session-002"


def test_c12_concurrent_creates_open_only_one(engine: Engine) -> None:
    cid = create_campaign(engine.paths, "Adventure 1", NOW)["id"]

    async def run() -> list[Any]:
        return await asyncio.gather(
            *(engine.create_session(cid, f"S{i}", _options()) for i in range(5)),
            return_exceptions=True,
        )

    results = asyncio.run(run())
    created = [r for r in results if isinstance(r, dict)]
    refused = [r for r in results if isinstance(r, SessionAlreadyOpenError)]
    assert len(created) == 1 and len(refused) == 4
    assert sorted(p.name for p in engine.paths.sessions_dir(cid).iterdir()) == ["session-001"]


# --- C13: session options ------------------------------------------------------------------------


def test_c13_defaults_and_valid_seed() -> None:
    options = _options(seed={"setting": "castle", "difficulty": "tricky", "creature": "a goose"})
    assert options.picture_interval_s == 300
    assert options.seed is not None and options.seed.difficulty == "tricky"
    for players in (1, 8):
        assert _options(players=players).players == players
    assert _options(view_mode="per-child", whisper=True).view_mode == "per-child"


@pytest.mark.parametrize(
    "overrides",
    [
        {"players": 0},
        {"players": 9},
        {"players": "2"},
        {"players": 2.5},
        {"players": True},
        {"view_mode": "solo"},
        {"view_mode": "Party"},
        {"picture_interval_s": 0},
        {"picture_interval_s": -5},
        {"picture_interval_s": "60"},
        {"whisper": "yes"},
        {"whisper": 1},
        {"seed": {"difficulty": "deadly"}},
        {"seed": {"setting": 5}},
        {"seed": {"unknown": "x"}},
        {"seed": "castle"},
        {"extra": 1},
    ],
)
def test_c13_invalid_options_refused(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _options(**overrides)


# --- C14: atomic writes --------------------------------------------------------------------------


def test_c14_records_are_written_through_temp_file_and_rename(
    paths: DataPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    replaced: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def spy(src: Any, dst: Any) -> None:
        replaced.append((Path(src), Path(dst)))
        real_replace(src, dst)

    monkeypatch.setattr(atomic.os, "replace", spy)
    cid = create_campaign(paths, "Adventure 1", NOW)["id"]
    create_session_files(paths, cid, "One", _options(), NOW)
    targets = {dst.name for _, dst in replaced}
    assert {"campaign.json", "session.json"} <= targets
    for src, dst in replaced:
        assert src.parent == dst.parent
        assert src.name.endswith(".tmp") and src != dst


def test_c14_failed_rename_leaves_old_file_and_no_temp(
    paths: DataPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = create_campaign(paths, "Adventure 1", NOW)["id"]
    file = paths.campaign_file(cid)
    before = file.read_bytes()

    def boom(src: Any, dst: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(atomic.os, "replace", boom)
    with pytest.raises(OSError):
        atomic.write_json_atomic(file, {"id": cid, "name": "changed"})
    assert file.read_bytes() == before
    assert [p.name for p in file.parent.iterdir() if p.name.endswith(".tmp")] == []


def test_c14_rename_retries_while_target_is_briefly_locked(
    paths: DataPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    real_replace = os.replace

    def locked_twice(src: Any, dst: Any) -> None:
        calls.append(str(dst))
        if len(calls) < 3:
            raise PermissionError("the target is open in another reader")
        real_replace(src, dst)

    monkeypatch.setattr(atomic.os, "replace", locked_twice)
    monkeypatch.setattr(atomic, "_REPLACE_RETRY_DELAY_S", 0)
    file = paths.data_dir / "record.json"
    atomic.write_json_atomic(file, {"a": 1})
    assert json.loads(file.read_text(encoding="utf-8")) == {"a": 1}
    assert len(calls) == 3


# --- C18: Windows reserved device names ----------------------------------------------------------

RESERVED = ["con", "prn", "aux", "nul", "com0", "com1", "com9", "lpt1", "lpt9"]


@pytest.mark.parametrize("name", RESERVED)
def test_c18_reserved_device_names_are_refused_as_ids(name: str) -> None:
    for value in (name, name.upper(), name.capitalize()):
        with pytest.raises(InvalidIdError):
            paths_module.validate_campaign_id(value)
        with pytest.raises(InvalidIdError):
            paths_module.validate_character_id(value)
    for spelled in (name.upper(), f"{name}.json", f"{name}.tar.gz", f"{name} ", f"{name}."):
        assert paths_module.is_reserved_device_name(spelled)


def test_c18_names_that_only_look_reserved_are_fine() -> None:
    for value in ("console", "com10", "nully", "con-2", "lpt", "auxiliary"):
        assert paths_module.validate_campaign_id(value) == value
        assert not paths_module.is_reserved_device_name(value)


@pytest.mark.parametrize(
    ("name", "base"),
    [("nul", "nul"), ("CON", "con"), ("Aux!", "aux"), ("com1", "com1"), ("LPT9", "lpt9")],
)
def test_c18_generated_ids_skip_reserved_names(name: str, base: str, paths: DataPaths) -> None:
    assert campaign_id_for(name) == f"{base}-2"
    assert character_id_for(name) == f"{base}-2"
    first = create_campaign(paths, name, NOW)
    second = create_campaign(paths, name, NOW)
    assert (first["id"], second["id"]) == (f"{base}-2", f"{base}-3")
    assert first["name"] == name
    folders = sorted(p.name for p in paths.campaigns_dir.iterdir())
    assert folders == [f"{base}-2", f"{base}-3"]


@pytest.mark.parametrize(
    "relative", ["campaigns/nul", "campaigns/AUX", "campaigns/ok/characters/con.json", "lpt1.txt"]
)
def test_c18_reserved_path_parts_refused_before_filesystem_access(
    relative: str, data_dir: Path
) -> None:
    with pytest.raises(InvalidIdError):
        resolve_inside(data_dir, relative)
    with pytest.raises(InvalidIdError):
        DataPaths(data_dir).character_file("ok", "con")
    assert list(data_dir.iterdir()) == []


# --- C23: a failed or cancelled write never lets a queued append corrupt the log -----------------


def test_c23_failed_write_with_appends_queued_stays_gap_free(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    real_append = engine_module.append_event
    started = threading.Event()
    release = threading.Event()
    failed: list[int] = []

    def flaky(target: Path, event: Any) -> None:
        if event.seq == 2 and not failed:
            failed.append(event.seq)
            started.set()
            release.wait(5)
            with target.open("ab") as handle:
                handle.write(encode_event(event)[:15])  # a partial line, no newline
            raise OSError("disk went away")
        real_append(target, event)

    monkeypatch.setattr(engine_module, "append_event", flaky)

    async def run() -> list[Any]:
        await engine.append(cid, sid, "steer_note", {"text": "one"})
        failing = asyncio.create_task(engine.append(cid, sid, "steer_note", {"text": "lost"}))
        await asyncio.to_thread(started.wait, 5)
        queued = [
            asyncio.create_task(engine.append(cid, sid, "steer_note", {"text": f"q{i}"}))
            for i in range(5)
        ]
        await asyncio.sleep(0.01)  # all five are now waiting on the session lock
        release.set()
        return await asyncio.gather(failing, *queued, return_exceptions=True)

    results = asyncio.run(run())
    assert isinstance(results[0], OSError)
    assert [e.seq for e in results[1:]] == [2, 3, 4, 5, 6]
    load = read_event_log(path)
    assert load.skipped == []
    assert [e.seq for e in load.events] == [1, 2, 3, 4, 5, 6]
    assert [e.data["text"] for e in load.events] == ["one", "q0", "q1", "q2", "q3", "q4"]
    assert path.with_name(path.name + BAD_TAIL_SUFFIX).read_bytes().startswith(b'{"seq":2')
    assert engine.rebuild_state(cid, sid) == engine.state(cid, sid)


def test_c23_cancelled_write_with_appends_queued_stays_gap_free(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    real_append = engine_module.append_event
    started = threading.Event()
    release = threading.Event()

    def slow_first(target: Path, event: Any) -> None:
        if event.seq == 1:
            started.set()
            release.wait(5)
        real_append(target, event)

    monkeypatch.setattr(engine_module, "append_event", slow_first)

    async def run() -> list[Any]:
        victim = asyncio.create_task(engine.append(cid, sid, "steer_note", {"text": "victim"}))
        await asyncio.to_thread(started.wait, 5)
        queued = [
            asyncio.create_task(engine.append(cid, sid, "steer_note", {"text": f"q{i}"}))
            for i in range(5)
        ]
        await asyncio.sleep(0.01)
        victim.cancel()
        await asyncio.sleep(0.05)  # a lock released early would let the queue write now
        release.set()
        return await asyncio.gather(victim, *queued, return_exceptions=True)

    results = asyncio.run(run())
    assert isinstance(results[0], asyncio.CancelledError)
    # The cancelled write finished in its thread before the lock passed on; the queue followed.
    assert [e.seq for e in results[1:]] == [2, 3, 4, 5, 6]
    load = read_event_log(path)
    assert load.skipped == []
    assert [e.seq for e in load.events] == [1, 2, 3, 4, 5, 6]
    assert load.events[0].data == {"text": "victim"}
    assert engine.state(cid, sid).version == 6
    assert engine.rebuild_state(cid, sid) == engine.state(cid, sid)


# --- C24: session_started / session_ended keep session.json in step with the log -----------------


def test_c24_lifecycle_events_update_session_json_atomically(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, sid = _new_session(engine)
    record = read_session(engine.paths, cid, sid)
    assert (record["status"], record["started_at"], record["ended_at"]) == ("lobby", None, None)
    assert engine.current_session() == (cid, sid)

    replaced: list[str] = []
    real_replace = os.replace

    def spy(src: Any, dst: Any) -> None:
        replaced.append(Path(dst).name)
        real_replace(src, dst)

    monkeypatch.setattr(atomic.os, "replace", spy)
    started = asyncio.run(engine.append(cid, sid, "session_started", {}))
    record = read_session(engine.paths, cid, sid)
    assert (record["status"], record["started_at"], record["ended_at"]) == (
        state_module.STATUS_PLAYING,
        started.ts,
        None,
    )
    assert replaced == ["session.json"]
    asyncio.run(engine.append(cid, sid, "steer_note", {"text": "x"}))
    asyncio.run(engine.append(cid, sid, "session_started", {}))  # a repeat changes nothing
    assert replaced == ["session.json"]
    assert engine.current_session() == (cid, sid)

    ended = asyncio.run(engine.append(cid, sid, "session_ended", {}))
    record = read_session(engine.paths, cid, sid)
    assert (record["status"], record["started_at"], record["ended_at"]) == (
        "ended",
        started.ts,
        ended.ts,
    )
    assert replaced == ["session.json", "session.json"]
    assert find_open_sessions(engine.paths) == []
    assert engine.current_session() is None


def test_c24_lost_session_json_write_is_repaired_from_the_log(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, sid = _new_session(engine)

    def crash(*args: Any, **kwargs: Any) -> bool:
        raise OSError("power cut after the log line")

    with monkeypatch.context() as m:
        m.setattr(engine_module, "update_session_record", crash)
        with pytest.raises(OSError):
            asyncio.run(engine.append(cid, sid, "session_ended", {}))
    lines = _lines(engine.paths.events_file(cid, sid))
    assert [line["type"] for line in lines] == ["session_ended"]
    assert read_session(engine.paths, cid, sid)["status"] == "lobby"  # stale record

    # The log wins: the open-session rule reloads the log and fixes session.json.
    assert engine.current_session() is None
    record = read_session(engine.paths, cid, sid)
    assert (record["status"], record["ended_at"]) == ("ended", lines[0]["ts"])
    with pytest.raises(SessionEndedError):
        asyncio.run(engine.append(cid, sid, "steer_note", {"text": "late"}))
    assert asyncio.run(engine.create_session(cid, "Two", _options()))["id"] == "session-002"


def test_c24_restart_reconciles_session_json_with_the_log(engine: Engine) -> None:
    cid, sid = _new_session(engine)
    path = engine.paths.events_file(cid, sid)
    _write_raw_events(
        path,
        [_rec(1, "session_started"), _rec(2, "steer_note"), _rec(3, "session_ended")],
    )
    fresh = Engine(engine.paths, clock=engine.clock)
    assert fresh.recover_open_sessions() == []
    record = read_session(engine.paths, cid, sid)
    assert (record["status"], record["started_at"], record["ended_at"]) == ("ended", NOW, NOW)
    assert find_open_sessions(engine.paths) == []
