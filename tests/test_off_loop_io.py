"""Blocking reads never run on the event loop (C27).

``read_json`` may sleep while it retries a read Windows briefly refuses, and SQLite calls block
on the database lock. Both must run in a worker thread (a sync handler, ``asyncio.to_thread``),
never on the single event loop that serves every client.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI

from dnd.config import Settings
from dnd.storage import atomic
from dnd.storage import campaigns as campaigns_storage
from dnd.storage import sessions as sessions_storage
from helpers import local_client, make_app

PIN = "97531864"


def _on_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


class BlockingCallSpy:
    """Records, for every ``read_json`` and ``sqlite3.connect`` call, whether it ran on the loop."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[tuple[str, bool]] = []
        real_read = atomic.read_json
        real_connect = sqlite3.connect

        def read_json(path: Any) -> Any:
            self.calls.append(("read_json", _on_event_loop()))
            return real_read(path)

        def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
            self.calls.append(("sqlite3.connect", _on_event_loop()))
            return real_connect(*args, **kwargs)

        for module in (atomic, campaigns_storage, sessions_storage):
            monkeypatch.setattr(module, "read_json", read_json)
        monkeypatch.setattr(sqlite3, "connect", connect)

    def on_loop(self) -> list[str]:
        return [name for name, on_loop in self.calls if on_loop]

    def count(self, name: str) -> int:
        return sum(1 for n, _ in self.calls if n == name)


def _exercise(app: FastAPI, valid_options: dict[str, object]) -> None:
    with local_client(app, client=("127.0.0.1", 50000)) as host:
        assert host.get("/api/auth/status").status_code == 200
        token = host.post("/api/auth/pin/setup", json={"pin": PIN}).json()["token"]
        assert host.post("/api/auth/pin/login", json={"pin": PIN}).status_code == 200
        host.headers["X-Dnd-Token"] = token
        assert host.post("/api/campaigns", json={"name": "Adventure 1"}).status_code == 201
        assert host.get("/api/campaigns").status_code == 200
        assert host.get("/api/campaigns/adventure-1").status_code == 200
        created = host.post(
            "/api/campaigns/adventure-1/sessions",
            json={"name": "First night", "options": valid_options},
        )
        assert created.status_code == 201
        for _ in range(3):
            assert host.get("/api/sessions/current").status_code == 200
    # A restart: loading the open session and token pruning happen at startup.
    with local_client(app) as again:
        again.headers["X-Dnd-Token"] = token
        assert again.get("/api/sessions/current").status_code == 200


def test_c27_no_blocking_read_or_sqlite_call_runs_on_the_event_loop(
    settings: Settings,
    fake_clock: Callable[[], str],
    valid_options: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy = BlockingCallSpy(monkeypatch)
    _exercise(make_app(settings, fake_clock), valid_options)
    # Not vacuous: the poll, the campaign reads, startup and auth really went through the spy.
    assert spy.count("read_json") >= 5
    assert spy.count("sqlite3.connect") >= 5
    assert spy.on_loop() == []


def test_c27_anchor_the_spy_sees_a_read_on_the_loop(
    settings: Settings, fake_clock: Callable[[], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # An async handler that reads directly is caught, so the test above can fail.
    spy = BlockingCallSpy(monkeypatch)
    app = make_app(settings, fake_clock)
    target = settings.data_dir / "probe.json"
    target.write_text("{}", encoding="utf-8")

    @app.get("/probe-async-read")
    async def probe() -> dict[str, Any]:
        return dict(sessions_storage.read_json(target))

    with local_client(app) as test_client:
        assert test_client.get("/probe-async-read").json() == {}
    assert spy.on_loop() == ["read_json"]
