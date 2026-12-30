"""The lobby through the FastAPI app: players, characters, Start, pairing seats, the parent view.

Test names carry the id of the coverage case they prove (C1..C4, C9, C10, C11, C17). Every call
is real HTTP (and WebSocket for C17) through the app, against a temporary data directory.
"""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dnd.api.players import decide_add_player, seat_limit
from dnd.config import MAX_PLAYERS, Settings
from dnd.core.auth import DEFAULT_TOKEN_TTL, TOKEN_HEADER, TokenScope, hash_token, issue_token
from dnd.core.auth import revoke_token as revoke
from dnd.core.errors import InvalidNameError, PlayersFullError
from dnd.core.pairing import PairRateLimiter
from dnd.core.text import BIDI_CONTROLS, BLANK_RENDERING, ZERO_WIDTH, clean_text, strip_controls
from dnd.db import connect
from dnd.game.state import GameState
from dnd.storage.atomic import write_json_atomic
from dnd.storage.paths import CHARACTER_FALLBACK_ID
from helpers import (
    EIGHT_PLAYERS,
    EIGHT_SEATS,
    PARTY_OPTIONS,
    VALID_OPTIONS,
    FakeMonotonic,
    FakeNow,
    append_event,
    local_client,
    make_app,
    open_session,
    pair_child,
    read_events,
)

LOOPBACK = ("127.0.0.1", 50000)
SERVER_ORIGIN = "http://127.0.0.1:8420"
SERVER_HOST = "127.0.0.1:8420"
PAIRING_CODES = "/api/auth/pairing-codes"
# Expected values spelled out here, not imported, so a change to the module's value fails a test
# (test_the_expected_constants_are_the_spelled_out_ones).
SEAT_MAXIMUM = 8
FALLBACK_CHARACTER_ID = "character"
TOKEN_LIFETIME_SECONDS = 24 * 60 * 60


def test_the_expected_constants_are_the_spelled_out_ones() -> None:
    assert MAX_PLAYERS == SEAT_MAXIMUM
    assert CHARACTER_FALLBACK_ID == FALLBACK_CHARACTER_ID
    assert DEFAULT_TOKEN_TTL.total_seconds() == TOKEN_LIFETIME_SECONDS


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}, body
    return response.status_code, body["error"]["code"]


@pytest.fixture
def now() -> FakeNow:
    return FakeNow()


@pytest.fixture
def app(settings: Settings, fake_clock: Callable[[], str], now: FakeNow) -> FastAPI:
    application = make_app(settings, fake_clock, auth_now=now)
    application.state.pair_limiter = PairRateLimiter(clock=FakeMonotonic())
    return application


@pytest.fixture
def parent(app: FastAPI, now: FakeNow) -> Iterator[TestClient]:
    with local_client(app, client=LOOPBACK) as test_client:
        conn = connect(app.state.db_path)
        try:
            test_client.headers[TOKEN_HEADER] = issue_token(
                conn, TokenScope.parent, now=now()
            ).token
        finally:
            conn.close()
        yield test_client


@pytest.fixture
def session(parent: TestClient) -> tuple[str, str]:
    """A per-child session for two players, none added yet."""
    return open_session(parent)


def _players(sid: str) -> str:
    return f"/api/sessions/{sid}/players"


def _character(sid: str, seat: str) -> str:
    return f"/api/sessions/{sid}/players/{seat}/character"


def _types(app: FastAPI, session: tuple[str, str]) -> list[str]:
    return [e["type"] for e in read_events(app, *session)]


def _save_character(app: FastAPI, cid: str, character_id: str, name: str) -> None:
    paths = app.state.engine.paths
    write_json_atomic(paths.character_file(cid, character_id), {"name": name})


def _view(parent: TestClient) -> dict[str, Any]:
    response = parent.get("/api/sessions/current")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


# --- C1: adding players ---------------------------------------------------------------------------


def test_c1_players_get_seats_in_order_and_events_are_appended(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    first = parent.post(_players(session[1]), json={"label": "Child A"})
    assert first.status_code == 201, first.text
    assert first.json() == {"seat": "p1", "version": 1}
    second = parent.post(
        _players(session[1]), json={"label": "Child B", "character_name": "Captain Pebble"}
    )
    assert second.json() == {"seat": "p2", "version": 3}
    events = read_events(app, *session)
    assert [(e["seq"], e["type"], e["data"]) for e in events] == [
        (1, "player_added", {"seat": "p1", "label": "Child A"}),
        (2, "player_added", {"seat": "p2", "label": "Child B"}),
        (
            3,
            "character_set",
            {"seat": "p2", "character_id": "captain-pebble", "name": "Captain Pebble"},
        ),
    ]
    players = _view(parent)["state"]["players"]
    assert [(p["seat"], p["label"], p["character_id"], p["name"]) for p in players] == [
        ("p1", "Child A", None, None),
        ("p2", "Child B", "captain-pebble", "Captain Pebble"),
    ]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"label": ""},
        {"label": "x" * 41},
        {"label": 7},
        {"label": None},
        {"label": ["Child A"]},
        {"label": "Child A", "character_name": ""},
        {"label": "Child A", "character_name": "x" * 61},
        {"label": "Child A", "character_name": 5},
        {"label": "Child A", "seat": "p3"},
    ],
)
def test_c1_c17_bodies_outside_the_limits_are_422_and_append_nothing(
    app: FastAPI, parent: TestClient, session: tuple[str, str], body: dict[str, Any]
) -> None:
    assert _err(parent.post(_players(session[1]), json=body)) == (422, "invalid_request")
    assert _types(app, session) == []


@pytest.mark.parametrize("body", [{"label": "   "}, {"label": "Child A", "character_name": " \t "}])
def test_c1_blank_text_is_refused_after_trimming(
    app: FastAPI, parent: TestClient, session: tuple[str, str], body: dict[str, Any]
) -> None:
    assert _err(parent.post(_players(session[1]), json=body)) == (422, "invalid_name")
    assert _types(app, session) == []


def test_c1_the_limits_themselves_are_accepted_and_whitespace_is_tidied(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    label = "L" * 40
    name = "N" * 60
    added = parent.post(_players(session[1]), json={"label": label, "character_name": name})
    assert added.status_code == 201, added.text
    tidy = parent.post(_players(session[1]), json={"label": "  Child   B "})
    assert tidy.status_code == 201
    events = read_events(app, *session)
    assert events[0]["data"]["label"] == label
    assert events[1]["data"]["name"] == name
    assert events[2]["data"]["label"] == "Child B"


def test_c1_the_players_option_caps_the_seats(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    for label in ("Child A", "Child B"):
        assert parent.post(_players(session[1]), json={"label": label}).status_code == 201
    before = _types(app, session)
    third = parent.post(_players(session[1]), json={"label": "Child C", "character_name": "Zip"})
    assert _err(third) == (409, "players_full")
    assert _types(app, session) == before


def test_c1_eight_seats_is_the_maximum_and_concurrent_adds_get_distinct_seats(
    app: FastAPI, parent: TestClient
) -> None:
    session = open_session(parent, options=EIGHT_SEATS)
    with ThreadPoolExecutor(max_workers=SEAT_MAXIMUM + 2) as pool:
        responses = list(
            pool.map(
                lambda label: parent.post(_players(session[1]), json={"label": label}),
                [*EIGHT_PLAYERS, "Child I", "Child J"],
            )
        )
    accepted = [r.json()["seat"] for r in responses if r.status_code == 201]
    refused = [_err(r) for r in responses if r.status_code != 201]
    assert sorted(accepted) == [f"p{n}" for n in range(1, 9)]
    assert refused == [(409, "players_full")] * 2
    assert _types(app, session) == ["player_added"] * 8
    seqs = [e["seq"] for e in read_events(app, *session)]
    assert seqs == list(range(1, 9))


@pytest.mark.parametrize(
    ("record", "limit"),
    [
        ({"options": {"players": 3}}, 3),
        ({"options": {"players": 12}}, SEAT_MAXIMUM),  # a hand-edited session.json
        ({"options": {"players": True}}, SEAT_MAXIMUM),
        ({"options": {}}, SEAT_MAXIMUM),
        ({}, SEAT_MAXIMUM),
    ],
)
def test_c1_the_eight_seat_maximum_holds_whatever_session_json_says(
    record: dict[str, Any], limit: int
) -> None:
    assert seat_limit(record) == limit
    full = GameState(players=[{"seat": f"p{n}"} for n in range(1, SEAT_MAXIMUM + 1)])
    with pytest.raises(PlayersFullError):
        decide_add_player(
            full, label="Child I", character_name=None, saved={}, limit=seat_limit(record)
        )


def test_c1_a_session_that_is_not_the_open_one_is_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    # Another session id (none such is open) and a malformed id.
    assert _err(parent.post(_players("session-002"), json={"label": "Child A"})) == (
        409,
        "session_not_open",
    )
    assert _err(parent.post(_players("session-1"), json={"label": "Child A"})) == (
        400,
        "invalid_id",
    )
    assert _err(parent.post("/api/sessions/session-002/start")) == (409, "session_not_open")
    assert _types(app, session) == []


def test_c1_an_ended_session_is_refused_everywhere(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    assert parent.post(_players(session[1]), json={"label": "Child A"}).status_code == 201
    append_event(parent, *session, "session_ended")
    before = _types(app, session)
    assert _err(parent.post(_players(session[1]), json={"label": "Child B"})) == (
        409,
        "session_not_open",
    )
    assert _err(parent.post(_character(session[1], "p1"), json={"character_name": "Zip"})) == (
        409,
        "session_not_open",
    )
    assert _err(parent.post(f"/api/sessions/{session[1]}/start")) == (409, "session_not_open")
    assert _types(app, session) == before


def test_c1_the_engine_refuses_a_session_that_ended_after_the_route_checked(
    parent: TestClient, session: tuple[str, str]
) -> None:
    # The route's open-session check and the engine's write are separate steps; the engine's own
    # check (under the session lock) refuses an append to an ended session.
    append_event(parent, *session, "session_ended")
    engine = parent.app.state.engine  # type: ignore[attr-defined]
    assert parent.portal is not None
    with pytest.raises(Exception) as info:
        parent.portal.call(
            engine.transact, *session, lambda state: [("player_added", {"seat": "p1"})]
        )
    assert getattr(info.value, "code", None) == "session_ended"


# --- C2: setting a character ----------------------------------------------------------------------


def test_c2_set_and_change_a_seats_character(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A"})
    first = parent.post(_character(session[1], "p1"), json={"character_name": "Sir Wobble"})
    assert first.status_code == 200, first.text
    assert first.json() == {"version": 2}
    second = parent.post(_character(session[1], "p1"), json={"character_name": "Lady Fizz"})
    assert second.json() == {"version": 3}
    player = _view(parent)["state"]["players"][0]
    assert (player["character_id"], player["name"]) == ("lady-fizz", "Lady Fizz")


def test_c2_an_unknown_seat_is_404(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A"})
    response = parent.post(_character(session[1], "p2"), json={"character_name": "Zip"})
    assert _err(response) == (404, "seat_not_found")
    assert _types(app, session) == ["player_added"]


@pytest.mark.parametrize("seat", ["p0", "p9", "P1", "party", "p1x", "%20p1"])
def test_c2_a_seat_failing_its_pattern_is_400(
    app: FastAPI, parent: TestClient, session: tuple[str, str], seat: str
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A"})
    response = parent.post(_character(session[1], seat), json={"character_name": "Zip"})
    assert _err(response) == (400, "invalid_id")
    assert _types(app, session) == ["player_added"]


@pytest.mark.parametrize(
    "body", [{}, {"character_name": ""}, {"character_name": "x" * 61}, {"name": "Zip"}]
)
def test_c2_c17_character_bodies_outside_the_limits_are_422(
    app: FastAPI, parent: TestClient, session: tuple[str, str], body: dict[str, Any]
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A"})
    assert _err(parent.post(_character(session[1], "p1"), json=body)) == (422, "invalid_request")
    assert _types(app, session) == ["player_added"]


# --- C3: characters reuse saved ones; ids follow section 3 ----------------------------------------


def test_c3_a_name_whose_slug_is_saved_reuses_that_character_and_its_saved_name(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    _save_character(app, cid, "baron-biscuit", "Baron Biscuit")
    assert _view(parent)["saved_characters"] == [
        {"character_id": "baron-biscuit", "name": "Baron Biscuit", "avatar_url": None}
    ]
    added = parent.post(
        _players(sid), json={"label": "Child A", "character_name": "baron  BISCUIT"}
    )
    assert added.status_code == 201, added.text
    parent.post(_players(sid), json={"label": "Child B"})
    parent.post(_character(sid, "p2"), json={"character_name": "Puddle"})
    players = _view(parent)["state"]["players"]
    assert (players[0]["character_id"], players[0]["name"]) == ("baron-biscuit", "Baron Biscuit")
    # Anchor: a name that is not saved gets its own id and keeps the name as typed.
    assert (players[1]["character_id"], players[1]["name"]) == ("puddle", "Puddle")


@pytest.mark.parametrize(
    ("typed", "character_id"),
    [
        ("Captain Pebble", "captain-pebble"),
        ("!!!", FALLBACK_CHARACTER_ID),
        ("\u2728\u2728", FALLBACK_CHARACTER_ID),
        ("Nul", "nul-2"),
        ("COM1", "com1-2"),
        ("Cr\u00e8me", "creme"),
        ("x" * 60, "x" * 56),
    ],
)
def test_c3_new_names_follow_the_section_3_id_rule(
    parent: TestClient, session: tuple[str, str], typed: str, character_id: str
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A", "character_name": typed})
    player = _view(parent)["state"]["players"][0]
    assert player["character_id"] == character_id
    assert player["name"] == typed


def test_c3_a_reserved_slug_does_not_reuse_an_unrelated_saved_holder_of_its_suffix(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    # "Nul" maps to nul-2, but the saved nul-2 is "Nul 2", another character: not reused.
    cid, sid = session
    _save_character(app, cid, "nul-2", "Nul 2")
    parent.post(_players(sid), json={"label": "Child A", "character_name": "Nul"})
    player = _view(parent)["state"]["players"][0]
    assert (player["character_id"], player["name"]) == ("nul-3", "Nul")
    # Anchor: typing the saved character's own name still reuses it.
    parent.post(_players(sid), json={"label": "Child B", "character_name": "nul 2"})
    player = _view(parent)["state"]["players"][1]
    assert (player["character_id"], player["name"]) == ("nul-2", "Nul 2")


def test_c3_a_reserved_slug_reuses_a_saved_character_of_the_same_name(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    cid, sid = session
    _save_character(app, cid, "nul-2", "Nul")
    parent.post(_players(sid), json={"label": "Child A", "character_name": "NUL"})
    player = _view(parent)["state"]["players"][0]
    assert (player["character_id"], player["name"]) == ("nul-2", "Nul")


def test_c3_a_reserved_slug_skips_an_unrelated_holder_in_this_session(
    parent: TestClient, session: tuple[str, str]
) -> None:
    sid = session[1]
    parent.post(_players(sid), json={"label": "Child A", "character_name": "Nul 2"})
    response = parent.post(_players(sid), json={"label": "Child B", "character_name": "Nul"})
    assert response.status_code == 201, response.text
    ids = [p["character_id"] for p in _view(parent)["state"]["players"]]
    assert ids == ["nul-2", "nul-3"]


@pytest.mark.parametrize(
    ("typed", "cleaned"),
    [
        ("Zip\u202eqaz", "Zipqaz"),  # right-to-left override
        ("\u2066Zip\u2069", "Zip"),  # isolate pair
        ("Zip\u200f", "Zip"),  # right-to-left mark
        ("Z\x00i\x1bp\x7f", "Zip"),  # NUL, ESC, DEL
        ("Zip\tthe\nGreat", "Zip the Great"),  # whitespace controls are word breaks
        ("Zi\u200bp", "Zip"),  # zero-width space
        ("Zip\u2060", "Zip"),  # word joiner
        ("\ufeffZip", "Zip"),  # byte order mark
        ("Z\u00adip", "Zip"),  # soft hyphen
        ("\u3164Zip", "Zip"),  # Hangul filler
    ],
)
def test_c3_labels_and_names_lose_control_and_bidi_characters(
    app: FastAPI, parent: TestClient, session: tuple[str, str], typed: str, cleaned: str
) -> None:
    cid, sid = session
    added = parent.post(_players(sid), json={"label": f"Child {typed}", "character_name": typed})
    assert added.status_code == 201, added.text
    player = _view(parent)["state"]["players"][0]
    assert player["label"] == f"Child {cleaned}"
    assert player["name"] == cleaned
    parent.post(_character(sid, "p1"), json={"character_name": f"Lady {typed}"})
    assert _view(parent)["state"]["players"][0]["name"] == f"Lady {cleaned}"
    # The stored events hold the cleaned text only.
    raw = app.state.engine.paths.events_file(cid, sid).read_text(encoding="utf-8")
    for ch in "\u202e\u2066\u2069\u200f\u200b\u2060\ufeff\u00ad\u3164":
        assert ch not in raw and json.dumps(ch)[1:-1] not in raw


# The characters cleaning removes, spelled out here, not imported, so adding or removing a member
# in the module (or here) fails a test.
# LRM, RLM, ALM; LRE, RLE, PDF, LRO, RLO; LRI, RLI, FSI, PDI.
STRIPPED_BIDI = frozenset(
    "\u200e\u200f\u061c\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)
# Zero-width space, word joiner, byte order mark, soft hyphen, Hangul filler.
STRIPPED_INVISIBLE = frozenset("\u200b\u2060\ufeff\u00ad\u3164")
# Representative non-whitespace controls: NUL, SOH, ESC, DEL and the C1 control CSI. (The
# whitespace controls, tab, newline, U+001C..U+001F and NEL, are word breaks instead.)
STRIPPED_CONTROLS = frozenset("\x00\x01\x1b\x7f\x9b")


def test_c3_the_stripped_sets_are_exactly_the_spelled_out_ones() -> None:
    assert BIDI_CONTROLS == STRIPPED_BIDI
    assert ZERO_WIDTH == STRIPPED_INVISIBLE


@pytest.mark.parametrize(
    "ch",
    [
        pytest.param(ch, id=f"U+{ord(ch):04X}")
        for ch in sorted(STRIPPED_BIDI | STRIPPED_INVISIBLE | STRIPPED_CONTROLS)
    ],
)
def test_c3_each_invisible_or_control_character_is_removed(ch: str) -> None:
    assert clean_text(f"Zi{ch}p", "name") == "Zip"
    with pytest.raises(InvalidNameError):
        clean_text(ch * 3, "name")


# Visible ink means a letter, number, punctuation or symbol (L*, N*, P*, S*) outside this set
# of letters and symbols that render as blank space. Spelled out here, not imported, so a change
# to the module's set fails a test.
VISIBLE_CATEGORY_INITIALS = "LNPS"
RENDERS_BLANK = frozenset("\u115f\u1160\u3164\uffa0\u2800\U00016fe4")

# One representative of every family that renders blank on its own.
BLANK_ON_ITS_OWN = {
    "text variation selector": "\ufe0e",
    "emoji variation selector": "\ufe0f",
    "supplementary variation selector": "\U000e0100",
    "Mongolian free variation selector": "\u180b",
    "Mongolian fourth free variation selector": "\u180f",
    "Mongolian vowel separator": "\u180e",
    "combining grapheme joiner": "\u034f",
    "Hangul choseong filler": "\u115f",
    "Hangul jungseong filler": "\u1160",
    "Hangul filler": "\u3164",
    "halfwidth Hangul filler": "\uffa0",
    "Khmer inherent vowel aq": "\u17b4",
    "Khmer inherent vowel aa": "\u17b5",
    "Khitan small script filler": "\U00016fe4",
    "braille pattern blank": "\u2800",
    "lone combining mark Mn": "\u0301",
    "lone spacing mark Mc": "\u0903",
    "lone enclosing mark Me": "\u20dd",
    "zero-width non-joiner": "\u200c",
    "zero-width joiner": "\u200d",
    "space separator Zs": "\u3000",
    "line separator Zl": "\u2028",
    "paragraph separator Zp": "\u2029",
    "control Cc": "\x00",
    "zero-width space Cf": "\u200b",
    "format Cf": "\u2061",
    "tag letter Cf": "\U000e0067",
    "private use Co": "\ue000",
    "surrogate Cs": "\ud800",
    "unassigned Cn": "\u0378",
}
BLANK_TYPED = [
    *(
        pytest.param(typed, id=f"{family} {shape}")
        for family, ch in BLANK_ON_ITS_OWN.items()
        for shape, typed in (("alone", ch), ("repeated", ch * 3), ("spaced", f" {ch} \t{ch} "))
    ),
    pytest.param("".join(BLANK_ON_ITS_OWN.values()), id="all families mixed"),
    pytest.param(" ".join(BLANK_ON_ITS_OWN.values()), id="all families mixed with spaces"),
]


@pytest.mark.parametrize("typed", BLANK_TYPED)
def test_c3_text_with_no_visible_ink_is_empty(typed: str) -> None:
    with pytest.raises(InvalidNameError):
        clean_text(typed, "name")
    assert clean_text(typed, "detail", allow_empty=True) == ""


@pytest.mark.parametrize(
    "typed",
    [
        pytest.param("Zip the Great", id="Latin"),
        pytest.param("Cre\u0300me Zo\u0308e", id="combining marks on base letters"),
        pytest.param("42", id="digits only"),
        pytest.param("?!", id="punctuation only"),
        pytest.param("\U0001f409\U0001f409", id="emoji only"),
        pytest.param("\U0001f44b\U0001f3fd", id="emoji with a skin tone"),
        pytest.param("\U0001f1fa\U0001f1f3", id="regional indicator flag"),
        pytest.param(
            "\U0001f3f4\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f",
            id="tag sequence flag",
        ),
        pytest.param("\U0001f9d9\u200d\u2640\ufe0f", id="emoji joined with a joiner"),
        pytest.param("1\ufe0f\u20e3", id="keycap"),
        pytest.param("\u9f8d\u738b", id="CJK"),
        pytest.param("\u0e21\u0e31\u0e07\u0e01\u0e23", id="Thai"),
        pytest.param("\u0628\u0627\u0631\u0648", id="Arabic script"),
        pytest.param("\u0928\u093e\u0917", id="Devanagari"),
        pytest.param("\u0628\u0627\u200c\u0631\u0648", id="Persian-style word with a non-joiner"),
        pytest.param("\u0915\u094d\u200d\u0937\u093e", id="Devanagari conjunct with a joiner"),
        pytest.param("Z\ufe00ip", id="letter with a variation selector"),
        pytest.param("\u1820\u180b", id="Mongolian letter with a free variation selector"),
        pytest.param("\u02b0", id="lone modifier letter"),
        pytest.param("\u3005", id="lone ideographic iteration mark"),
    ],
)
def test_c3_text_with_visible_ink_is_kept_unchanged(typed: str) -> None:
    assert clean_text(typed, "name") == typed
    assert clean_text(typed, "detail", allow_empty=True) == typed


def test_c3_every_code_point_alone_is_kept_only_if_it_renders_ink() -> None:
    assert BLANK_RENDERING == RENDERS_BLANK
    wrong: list[str] = []
    marks: list[str] = []
    for cp in range(0x110000):
        ch = chr(cp)
        initial = unicodedata.category(ch)[0]
        if initial == "M":
            marks.append(ch)
        visible = (
            initial in VISIBLE_CATEGORY_INITIALS
            and ch not in RENDERS_BLANK
            and strip_controls(ch) == ch
        )
        if clean_text(ch, "name", allow_empty=True) != (ch if visible else ""):
            wrong.append(f"U+{cp:04X}")
    # A mark or variation selector on a visible base letter is kept.
    wrong += [f"Z+U+{ord(m):04X}" for m in marks if clean_text(f"Z{m}", "name") != f"Z{m}"]
    assert not wrong, wrong[:20]


@pytest.mark.parametrize(
    "typed",
    [
        "\u202e\u202c",
        "\x00\x01",
        " \u200f ",
        "\u200b\ufeff",
        "\u00ad\u3164\u2060",
        " \u200d ",
        "\u200c\u200c",
        "\ufe0f\u0301",
        "\u115f \u2800",
    ],
)
def test_c3_a_name_with_no_visible_ink_is_refused_by_both_routes(
    parent: TestClient, session: tuple[str, str], typed: str
) -> None:
    sid = session[1]
    assert _err(parent.post(_players(sid), json={"label": typed})) == (422, "invalid_name")
    response = parent.post(_players(sid), json={"label": "Child A", "character_name": typed})
    assert _err(response) == (422, "invalid_name")


def test_c3_a_saved_fallback_character_is_reused_for_an_empty_slug(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    _save_character(app, session[0], FALLBACK_CHARACTER_ID, "The Hum")
    parent.post(_players(session[1]), json={"label": "Child A", "character_name": "???"})
    player = _view(parent)["state"]["players"][0]
    assert (player["character_id"], player["name"]) == (FALLBACK_CHARACTER_ID, "The Hum")


def test_c3_two_seats_cannot_hold_the_same_character(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    sid = session[1]
    parent.post(_players(sid), json={"label": "Child A", "character_name": "Sir Wobble"})
    # Adding a player with a taken character appends nothing at all (no half-added player).
    response = parent.post(_players(sid), json={"label": "Child B", "character_name": "sir wobble"})
    assert _err(response) == (409, "character_taken")
    assert _types(app, session) == ["player_added", "character_set"]
    parent.post(_players(sid), json={"label": "Child B"})
    response = parent.post(_character(sid, "p2"), json={"character_name": "SIR-WOBBLE"})
    assert _err(response) == (409, "character_taken")
    # Two different names with one slug are one character too.
    response = parent.post(_character(sid, "p2"), json={"character_name": "Sir  Wobble!"})
    assert _err(response) == (409, "character_taken")
    # The seat that holds it may set it again; once it lets go, another seat may take it.
    assert parent.post(_character(sid, "p1"), json={"character_name": "Sir Wobble"}).is_success
    assert parent.post(_character(sid, "p1"), json={"character_name": "Lady Fizz"}).is_success
    assert parent.post(_character(sid, "p2"), json={"character_name": "Sir Wobble"}).is_success


def test_c3_concurrent_claims_of_one_character_give_it_to_one_seat(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    sid = session[1]
    for label in ("Child A", "Child B"):
        parent.post(_players(sid), json={"label": label})
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda seat: parent.post(_character(sid, seat), json={"character_name": "Zip"}),
                ["p1", "p2"],
            )
        )
    assert sorted(r.status_code for r in responses) == [200, 409]
    holders = [p for p in _view(parent)["state"]["players"] if p["character_id"] == "zip"]
    assert len(holders) == 1


# --- C4: Start ------------------------------------------------------------------------------------


def test_c4_start_with_no_players_is_refused(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    assert _err(parent.post(f"/api/sessions/{session[1]}/start")) == (409, "no_players")
    assert _types(app, session) == []


def test_c4_start_appends_session_started_once(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A"})
    started = parent.post(f"/api/sessions/{session[1]}/start")
    assert started.status_code == 200, started.text
    assert started.json() == {"version": 2}
    assert _types(app, session) == ["player_added", "session_started"]
    assert _view(parent)["state"]["status"] == "playing"
    record = json.loads(app.state.engine.paths.session_file(*session).read_text(encoding="utf-8"))
    assert record["status"] == "playing"
    assert record["started_at"] is not None
    again = parent.post(f"/api/sessions/{session[1]}/start")
    assert _err(again) == (409, "session_already_started")
    assert _types(app, session) == ["player_added", "session_started"]


def test_c4_concurrent_starts_append_one_event(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A"})
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(
            pool.map(lambda _: parent.post(f"/api/sessions/{session[1]}/start"), range(4))
        )
    assert sorted(r.status_code for r in responses) == [200, 409, 409, 409]
    assert _types(app, session).count("session_started") == 1


# --- C9: pairing codes only for seats someone can use ---------------------------------------------


def test_c9_a_seat_with_no_player_gets_no_code(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    assert _err(parent.post(PAIRING_CODES, json={"seat": "p1"})) == (409, "seat_not_pairable")
    parent.post(_players(session[1]), json={"label": "Child A"})
    assert parent.post(PAIRING_CODES, json={"seat": "p1"}).status_code == 200
    assert _err(parent.post(PAIRING_CODES, json={"seat": "p2"})) == (409, "seat_not_pairable")
    rows = _codes(app)
    assert [row["seat"] for row in rows] == ["p1"]


def test_c9_party_is_refused_in_a_per_child_session(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A"})
    assert _err(parent.post(PAIRING_CODES, json={"seat": "party"})) == (409, "seat_not_pairable")
    assert _codes(app) == []


def test_c9_a_party_session_pairs_one_shared_screen_and_no_seats(
    app: FastAPI, parent: TestClient
) -> None:
    open_session(parent, options=PARTY_OPTIONS, players=EIGHT_PLAYERS[:2])
    # Seats with players are refused too: a party session has one shared screen.
    for seat in ("p1", "p2", "p3"):
        assert _err(parent.post(PAIRING_CODES, json={"seat": seat})) == (409, "seat_not_pairable")
    assert parent.post(PAIRING_CODES, json={"seat": "party"}).status_code == 200
    assert [row["seat"] for row in _codes(app)] == ["party"]


def test_c9_a_party_screen_may_pair_before_any_player_is_added(
    parent: TestClient,
) -> None:
    open_session(parent, options=PARTY_OPTIONS)
    assert parent.post(PAIRING_CODES, json={"seat": "party"}).status_code == 200


def _codes(app: FastAPI) -> list[sqlite3.Row]:
    conn = connect(app.state.db_path)
    try:
        return list(conn.execute("SELECT * FROM pairing_codes"))
    finally:
        conn.close()


# --- C10: the parent view -------------------------------------------------------------------------


def test_c10_the_parent_view_shows_players_pairing_state_and_saved_characters(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    cid, sid = session
    _save_character(app, cid, "baron-biscuit", "Baron Biscuit")
    parent.post(_players(sid), json={"label": "Child A", "character_name": "Baron Biscuit"})
    parent.post(_players(sid), json={"label": "Child B"})
    view = _view(parent)
    assert view["paired_seats"] == []
    assert [
        (p["seat"], p["label"], p["character_id"], p["name"]) for p in view["state"]["players"]
    ] == [("p1", "Child A", "baron-biscuit", "Baron Biscuit"), ("p2", "Child B", None, None)]
    assert view["saved_characters"] == [
        {"character_id": "baron-biscuit", "name": "Baron Biscuit", "avatar_url": None}
    ]
    token = pair_child(app, parent, "p2")
    assert _view(parent)["paired_seats"] == ["p2"]
    # A revoked or expired token is not a live pairing.
    conn = connect(app.state.db_path)
    try:
        revoke(conn, hash_token(token), now=now())
    finally:
        conn.close()
    assert _view(parent)["paired_seats"] == []
    pair_child(app, parent, "p1")
    assert _view(parent)["paired_seats"] == ["p1"]
    now.advance(seconds=TOKEN_LIFETIME_SECONDS)
    conn = connect(app.state.db_path)
    try:  # the parent's own token expired with it; sign in again
        parent.headers[TOKEN_HEADER] = issue_token(conn, TokenScope.parent, now=now()).token
    finally:
        conn.close()
    assert _view(parent)["paired_seats"] == []


def test_c10_tokens_of_another_session_do_not_count_as_paired(
    app: FastAPI, parent: TestClient, session: tuple[str, str], now: FakeNow
) -> None:
    parent.post(_players(session[1]), json={"label": "Child A"})
    conn = connect(app.state.db_path)
    try:
        issue_token(
            conn,
            TokenScope.child,
            campaign_id=session[0],
            session_id="session-009",
            seat="p1",
            now=now(),
        )
        issue_token(conn, TokenScope.parent, now=now())
    finally:
        conn.close()
    assert _view(parent)["paired_seats"] == []


# --- C11: session options -------------------------------------------------------------------------


def test_c11_the_setup_options_are_stored_with_the_seed(parent: TestClient) -> None:
    options = {
        "whisper": False,
        "players": 3,
        "view_mode": "party",
        "picture_interval_s": 90,
        "seed": {"setting": "castle", "difficulty": "tricky", "creature": "a sleepy dragon"},
    }
    cid = parent.post("/api/campaigns", json={"name": "Adventure 1"}).json()["id"]
    created = parent.post(f"/api/campaigns/{cid}/sessions", json={"name": "S", "options": options})
    assert created.status_code == 201, created.text
    stored = _view(parent)["session"]["options"]
    assert stored["players"] == 3
    assert stored["view_mode"] == "party"
    assert stored["picture_interval_s"] == 90
    assert stored["seed"]["setting"] == "castle"
    assert stored["seed"]["difficulty"] == "tricky"


@pytest.mark.parametrize(
    "options",
    [
        {**VALID_OPTIONS, "players": 0},
        {**VALID_OPTIONS, "players": 9},
        {**VALID_OPTIONS, "view_mode": "both"},
        {**VALID_OPTIONS, "picture_interval_s": 0},
        {**VALID_OPTIONS, "seed": {"difficulty": "scary"}},
        {**VALID_OPTIONS, "seed": {"setting": "x" * 201}},
        {**VALID_OPTIONS, "seed": {"weather": "rain"}},
    ],
)
def test_c11_invalid_options_are_422(parent: TestClient, options: dict[str, Any]) -> None:
    cid = parent.post("/api/campaigns", json={"name": "Adventure 1"}).json()["id"]
    response = parent.post(f"/api/campaigns/{cid}/sessions", json={"name": "S", "options": options})
    assert _err(response) == (422, "invalid_request")


# --- C17: every new state-changing route signals session.state ------------------------------------


def test_c17_each_new_route_returns_its_version_and_publishes_a_signal(
    app: FastAPI, parent: TestClient, session: tuple[str, str]
) -> None:
    sid = session[1]
    with parent.websocket_connect(
        "/ws", headers={"host": SERVER_HOST, "origin": SERVER_ORIGIN}
    ) as ws:
        ws.send_json({"type": "auth", "token": parent.headers[TOKEN_HEADER]})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "subscribe", "topics": ["session.state"]})
        assert ws.receive_json()["type"] == "subscribed"

        def signals(count: int) -> list[int]:
            out = []
            for _ in range(count):
                message = ws.receive_json()
                assert message["topic"] == "session.state", message
                out.append(message["payload"]["version"])
            return out

        added = parent.post(_players(sid), json={"label": "Child A", "character_name": "Zip"})
        assert added.json() == {"seat": "p1", "version": 2}
        assert signals(2) == [1, 2]
        changed = parent.post(_character(sid, "p1"), json={"character_name": "Zap"})
        assert changed.json() == {"version": 3}
        assert signals(1) == [3]
        started = parent.post(f"/api/sessions/{sid}/start")
        assert started.json() == {"version": 4}
        assert signals(1) == [4]
