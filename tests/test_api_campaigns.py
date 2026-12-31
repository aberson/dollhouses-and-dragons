"""Campaign and session routes through the FastAPI app (the production entry point)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dnd.api import campaigns as campaigns_api
from dnd.config import Settings
from helpers import local_client, make_app


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    return response.status_code, body["error"]["code"]


def _create_campaign(client: TestClient, name: str) -> str:
    response = client.post("/api/campaigns", json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _create_session(
    client: TestClient, cid: str, options: dict[str, object], name: str = "First night"
) -> Any:
    return client.post(f"/api/campaigns/{cid}/sessions", json={"name": name, "options": options})


# --- Done-when 1, C1, C4 -------------------------------------------------------------------------


def test_create_campaign_and_session_makes_the_folders(
    client: TestClient, data_dir: Path, valid_options: dict[str, object]
) -> None:
    response = client.post("/api/campaigns", json={"name": "Adventure 1"})
    assert response.status_code == 201
    assert response.json() == {"id": "adventure-1", "name": "Adventure 1"}

    response = _create_session(client, "adventure-1", valid_options)
    assert response.status_code == 201, response.text
    assert response.json() == {"id": "session-001"}

    folder = data_dir / "campaigns" / "adventure-1" / "sessions" / "session-001"
    assert (folder / "session.json").is_file()
    assert (folder / "events.jsonl").is_file()
    assert (data_dir / "campaigns" / "adventure-1" / "campaign.json").is_file()
    session = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    assert session["name"] == "First night"
    assert session["status"] == "lobby"
    assert session["options"] == {
        "whisper": True,
        "players": 2,
        "view_mode": "per-child",
        "picture_interval_s": 300,
        "seed": None,
    }


def test_campaign_list_and_detail(client: TestClient, valid_options: dict[str, object]) -> None:
    assert client.get("/api/campaigns").json() == []
    cid = _create_campaign(client, "Adventure 1")
    _create_session(client, cid, valid_options)
    assert client.get("/api/campaigns").json() == [
        {"id": "adventure-1", "name": "Adventure 1", "sessions": 1}
    ]
    detail = client.get(f"/api/campaigns/{cid}").json()
    assert detail == {
        "id": "adventure-1",
        "name": "Adventure 1",
        "story_so_far": "",
        "summary_pending": None,
        "characters": [],
        "sessions": [{"id": "session-001", "name": "First night", "status": "lobby"}],
    }


def test_saved_characters_listed_with_avatar_url(client: TestClient, data_dir: Path) -> None:
    cid = _create_campaign(client, "Adventure 1")
    chars = data_dir / "campaigns" / cid / "characters"
    (chars / "mr-black.json").write_text(json.dumps({"name": "Mr. Black"}), encoding="utf-8")
    (chars / "mr-black.jpg").write_bytes(b"\xff\xd8\xff")
    (chars / "pip.json").write_text(json.dumps({"name": "Pip"}), encoding="utf-8")
    (chars / "Bad Name.json").write_text("{}", encoding="utf-8")
    detail = client.get(f"/api/campaigns/{cid}").json()
    assert detail["characters"] == [
        {
            "character_id": "mr-black",
            "name": "Mr. Black",
            "avatar_url": "/api/files/adventure-1/characters/mr-black",
        },
        {"character_id": "pip", "name": "Pip", "avatar_url": None},
    ]


# --- C2, C3 through the API ----------------------------------------------------------------------


def test_fallback_and_collision_ids_through_api(client: TestClient) -> None:
    assert _create_campaign(client, "🐉✨") == "campaign"
    assert _create_campaign(client, "!!!") == "campaign-2"
    assert _create_campaign(client, "Adventure 1") == "adventure-1"
    assert _create_campaign(client, "Adventure 1") == "adventure-1-2"
    names = {c["id"]: c["name"] for c in client.get("/api/campaigns").json()}
    assert names == {
        "campaign": "🐉✨",
        "campaign-2": "!!!",
        "adventure-1": "Adventure 1",
        "adventure-1-2": "Adventure 1",
    }


@pytest.mark.parametrize(
    "body",
    [{}, {"name": ""}, {"name": "   "}, {"name": 5}, {"name": "x" * 101}, {"name": "a", "x": 1}],
)
def test_bad_campaign_body_refused(client: TestClient, body: dict[str, Any]) -> None:
    status, code = _err(client.post("/api/campaigns", json=body))
    assert status == 422
    assert code in {"invalid_request", "invalid_name"}
    assert client.get("/api/campaigns").json() == []


# --- C5, C6 through the API ----------------------------------------------------------------------


# Percent-encoded so the router hands them to the {cid} handler as one segment (a literal "/"
# or ".." would be split or normalised before routing and never reach the id check).
@pytest.mark.parametrize(
    "cid",
    ["Adventure-1", "..%5C..%5Cescape", "%2E%2E", "c%3A", "x" * 65, "nul", "COM1"],
)
def test_bad_campaign_id_in_url_refused(
    client: TestClient, cid: str, valid_options: dict[str, object], data_dir: Path
) -> None:
    around = data_dir.parent
    before = sorted(p.name for p in around.iterdir())
    status, code = _err(client.get(f"/api/campaigns/{cid}"))
    assert (status, code) == (400, "invalid_id")
    status, code = _err(_create_session(client, cid, valid_options))
    assert (status, code) == (400, "invalid_id")
    # Only the auth database (created at startup) is there; no campaign folder or file.
    assert [p.name for p in data_dir.iterdir() if not p.name.startswith("app.db")] == []
    assert sorted(p.name for p in around.iterdir()) == before  # nothing next to it either


def test_reserved_device_name_campaign_gets_a_safe_id(client: TestClient, data_dir: Path) -> None:
    assert _create_campaign(client, "nul") == "nul-2"
    assert _create_campaign(client, "CON") == "con-2"
    assert sorted(p.name for p in (data_dir / "campaigns").iterdir()) == ["con-2", "nul-2"]
    assert client.get("/api/campaigns/nul-2").json()["name"] == "nul"


def test_unknown_campaign_is_404(client: TestClient, valid_options: dict[str, object]) -> None:
    assert _err(client.get("/api/campaigns/nope")) == (404, "campaign_not_found")
    assert _err(_create_session(client, "nope", valid_options)) == (404, "campaign_not_found")


# --- C12 through the API -------------------------------------------------------------------------


def test_second_open_session_refused(
    client: TestClient, valid_options: dict[str, object], data_dir: Path
) -> None:
    cid = _create_campaign(client, "Adventure 1")
    other = _create_campaign(client, "Other")
    assert _create_session(client, cid, valid_options).status_code == 201
    assert _err(_create_session(client, cid, valid_options)) == (409, "session_already_open")
    assert _err(_create_session(client, other, valid_options)) == (409, "session_already_open")
    assert not (data_dir / "campaigns" / other / "sessions" / "session-001").exists()
    assert not (data_dir / "campaigns" / cid / "sessions" / "session-002").exists()


def test_current_session_404_then_parent_view(
    client: TestClient, valid_options: dict[str, object]
) -> None:
    assert _err(client.get("/api/sessions/current")) == (404, "no_open_session")
    cid = _create_campaign(client, "Adventure 1")
    options = dict(valid_options, seed={"setting": "castle", "difficulty": "gentle"})
    _create_session(client, cid, options)
    view = client.get("/api/sessions/current").json()
    assert view["campaign"] == {"id": "adventure-1", "name": "Adventure 1"}
    assert view["session"]["id"] == "session-001"
    assert view["session"]["name"] == "First night"
    assert view["session"]["options"]["seed"] == {
        "setting": "castle",
        "terrain": None,
        "inhabitants": None,
        "difficulty": "gentle",
        "creature": None,
    }
    assert view["state"]["status"] == "lobby"
    assert view["state"]["version"] == 0
    assert view["suggestions"] == []
    assert view["suggested_set"] is None
    assert view["story_so_far"] == ""
    assert view["saved_characters"] == []
    assert set(view) == {
        "campaign",
        "session",
        "state",
        "suggestions",
        "story_so_far",
        "saved_characters",
        "paired_seats",
        "open_avatar_seats",
        "rounds",
        "undo_action_set_id",
        "child_views",
        "devices",
        "suggested_set",
    }
    assert view["paired_seats"] == []
    assert view["open_avatar_seats"] == []


def test_ended_session_frees_the_slot(
    client: TestClient, valid_options: dict[str, object], data_dir: Path
) -> None:
    cid = _create_campaign(client, "Adventure 1")
    _create_session(client, cid, valid_options)
    # No End route until Step 11: append session_ended through the app's own engine and loop.
    engine = client.app.state.engine  # type: ignore[attr-defined]
    assert client.portal is not None
    client.portal.call(engine.append, cid, "session-001", "session_ended", {})
    file = data_dir / "campaigns" / cid / "sessions" / "session-001" / "session.json"
    assert json.loads(file.read_text(encoding="utf-8"))["status"] == "ended"
    detail = client.get(f"/api/campaigns/{cid}").json()
    assert detail["sessions"][0]["status"] == "ended"
    assert _err(client.get("/api/sessions/current")) == (404, "no_open_session")
    response = _create_session(client, cid, valid_options, name="Second night")
    assert response.json() == {"id": "session-002"}
    assert client.get("/api/sessions/current").json()["session"]["id"] == "session-002"


# --- C13 through the API -------------------------------------------------------------------------


# The full option matrix lives in test_storage.py (the model owns it); here one bad value and
# one missing field prove the route answers 422 and creates nothing.
@pytest.mark.parametrize(
    "options",
    [
        {"whisper": True, "players": 9, "view_mode": "party"},
        {"players": 2, "view_mode": "party"},
    ],
)
def test_bad_options_refused_with_422(
    client: TestClient, options: dict[str, Any], data_dir: Path
) -> None:
    cid = _create_campaign(client, "Adventure 1")
    assert _err(_create_session(client, cid, options)) == (422, "invalid_request")
    assert list((data_dir / "campaigns" / cid / "sessions").iterdir()) == []


def test_session_body_requires_name_and_options(client: TestClient) -> None:
    cid = _create_campaign(client, "Adventure 1")
    response = client.post(f"/api/campaigns/{cid}/sessions", json={"name": "x"})
    assert _err(response) == (422, "invalid_request")
    response = client.post(
        f"/api/campaigns/{cid}/sessions",
        json={"name": "", "options": {"whisper": True, "players": 1, "view_mode": "party"}},
    )
    assert _err(response) == (422, "invalid_name")


# --- C10 through the app: restart recovery runs at startup ---------------------------------------


def test_restart_recovery_through_app_startup(
    data_dir: Path,
    valid_options: dict[str, object],
    fake_clock: Callable[[], str],
    authorize: Callable[[TestClient], TestClient],
) -> None:
    settings = Settings(data_dir=data_dir)
    with local_client(make_app(settings, fake_clock)) as first:
        authorize(first)
        cid = _create_campaign(first, "Adventure 1")
        sid = _create_session(first, cid, valid_options).json()["id"]
    events = data_dir / "campaigns" / cid / "sessions" / sid / "events.jsonl"
    line = {
        "seq": 1,
        "ts": "2026-01-01T00:00:00.000Z",
        "type": "image_requested",
        "data": {"job_id": "job-1", "purpose": "scene", "prompt": "a castle"},
    }
    events.write_bytes(json.dumps(line).encode() + b"\n" + b'{"seq": 2, "ts": "2026-01')

    with local_client(make_app(settings, fake_clock)) as second:
        authorize(second)
        # Recovery already ran in the lifespan, before this request.
        records = [json.loads(x) for x in events.read_text(encoding="utf-8").split("\n") if x]
        assert [r["type"] for r in records] == ["image_requested", "image_failed"]
        assert records[1]["seq"] == 2
        assert records[1]["data"] == {"job_id": "job-1", "reason": "restart"}
        view = second.get("/api/sessions/current").json()
        assert view["state"]["open_jobs"] == []
        assert view["state"]["version"] == 2


def test_unknown_route_uses_error_shape(client: TestClient) -> None:
    assert _err(client.get("/api/nothing-here")) == (404, "not_found")


# --- error envelope and partial folders ----------------------------------------------------------


def test_unexpected_error_keeps_the_error_envelope(
    settings: Settings,
    fake_clock: Callable[[], str],
    monkeypatch: pytest.MonkeyPatch,
    authorize: Callable[[TestClient], TestClient],
) -> None:
    def broken(*args: object) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr(campaigns_api, "list_campaigns", broken)
    app = make_app(settings, fake_clock)
    with local_client(app, raise_server_exceptions=False) as client:
        authorize(client)
        assert _err(client.get("/api/campaigns")) == (500, "internal_error")


def test_session_folder_without_record_does_not_hide_the_campaign(
    client: TestClient, data_dir: Path
) -> None:
    cid = _create_campaign(client, "Adventure 1")
    (data_dir / "campaigns" / cid / "sessions" / "session-001").mkdir()
    detail = client.get(f"/api/campaigns/{cid}")
    assert detail.status_code == 200
    assert detail.json()["sessions"] == []
