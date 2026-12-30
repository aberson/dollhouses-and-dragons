"""JSON reads retry a briefly refused read (C15); request names have a length limit (C16)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dnd.config import MAX_NAME_LENGTH
from dnd.storage import atomic
from dnd.storage.atomic import read_json, write_json_atomic


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}
    return response.status_code, body["error"]["code"]


def _open_session(client: TestClient, options: dict[str, object]) -> Path:
    assert client.post("/api/campaigns", json={"name": "Adventure 1"}).status_code == 201
    response = client.post(
        "/api/campaigns/adventure-1/sessions", json={"name": "First night", "options": options}
    )
    assert response.status_code == 201
    data_dir = client.app.state.engine.paths.data_dir  # type: ignore[attr-defined]
    return Path(data_dir) / "campaigns" / "adventure-1" / "sessions" / "session-001"


# --- C15 -----------------------------------------------------------------------------------------


def test_c15_poll_survives_a_briefly_refused_read(
    client: TestClient, valid_options: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    session_dir = _open_session(client, valid_options)
    target = session_dir / "session.json"
    real_read_text = Path.read_text
    refusals = {"left": 3}

    def flaky(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == target and refusals["left"] > 0:
            refusals["left"] -= 1
            raise PermissionError(13, "The process cannot access the file", str(self))
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky)
    response = client.get("/api/sessions/current")
    assert response.status_code == 200, response.text
    assert response.json()["session"]["id"] == "session-001"
    assert refusals["left"] == 0  # the refusals really happened


def test_c15_poll_during_real_rewrites_never_500s(
    client: TestClient, valid_options: dict[str, object]
) -> None:
    session_dir = _open_session(client, valid_options)
    target = session_dir / "session.json"
    record = read_json(target)
    stop = threading.Event()
    errors: list[BaseException] = []

    def rewrite() -> None:
        try:
            while not stop.is_set():
                write_json_atomic(target, record)
        except BaseException as exc:  # surfaced below
            errors.append(exc)

    writer = threading.Thread(target=rewrite)
    writer.start()
    try:
        statuses = [client.get("/api/sessions/current").status_code for _ in range(150)]
    finally:
        stop.set()
        writer.join(timeout=30)
    assert errors == []
    assert set(statuses) == {200}


def test_c15_read_gives_up_after_bounded_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "x.json"
    target.write_text("{}", encoding="utf-8")
    calls = {"n": 0}

    def always_locked(self: Path, *args: Any, **kwargs: Any) -> str:
        calls["n"] += 1
        raise PermissionError(13, "locked", str(self))

    monkeypatch.setattr(Path, "read_text", always_locked)
    monkeypatch.setattr(atomic.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        read_json(target)
    assert calls["n"] == atomic._READ_ATTEMPTS


def test_c15_missing_or_bad_files_are_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slept: list[float] = []
    monkeypatch.setattr(atomic.time, "sleep", slept.append)
    with pytest.raises(FileNotFoundError):
        read_json(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        read_json(bad)
    assert slept == []


def test_c15_session_file_vanishing_after_check_is_not_found(
    client: TestClient, valid_options: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    session_dir = _open_session(client, valid_options)
    target = session_dir / "session.json"
    real_read_text = Path.read_text

    def vanished(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == target:
            raise FileNotFoundError(2, "gone", str(self))
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", vanished)
    # read_session turns the race into session_not_found; the campaign detail skips that session.
    response = client.get("/api/campaigns/adventure-1")
    assert response.status_code == 200
    assert response.json()["sessions"] == []


# --- C16 -----------------------------------------------------------------------------------------


def test_c16_campaign_name_over_limit_is_422_before_any_work(
    client: TestClient, data_dir: Path
) -> None:
    status, code = _err(client.post("/api/campaigns", json={"name": "a" * (MAX_NAME_LENGTH + 1)}))
    assert (status, code) == (422, "invalid_request")
    assert not (data_dir / "campaigns").exists()
    # Spaces count too: the limit applies to the raw field, before trimming.
    padded = "a" + " " * MAX_NAME_LENGTH
    assert _err(client.post("/api/campaigns", json={"name": padded})) == (422, "invalid_request")
    assert not (data_dir / "campaigns").exists()


def test_c16_campaign_name_at_limit_is_accepted(client: TestClient) -> None:
    response = client.post("/api/campaigns", json={"name": "a" * MAX_NAME_LENGTH})
    assert response.status_code == 201


def test_c16_session_name_over_limit_is_422(
    client: TestClient, valid_options: dict[str, object], data_dir: Path
) -> None:
    assert client.post("/api/campaigns", json={"name": "Adventure 1"}).status_code == 201
    response = client.post(
        "/api/campaigns/adventure-1/sessions",
        json={"name": "s" * (MAX_NAME_LENGTH + 1), "options": valid_options},
    )
    assert _err(response) == (422, "invalid_request")
    assert not (data_dir / "campaigns" / "adventure-1" / "sessions" / "session-001").exists()
    ok = client.post(
        "/api/campaigns/adventure-1/sessions",
        json={"name": "s" * MAX_NAME_LENGTH, "options": valid_options},
    )
    assert ok.status_code == 201
