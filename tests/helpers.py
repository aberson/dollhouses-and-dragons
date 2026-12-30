"""Test helpers: build the app the way ``dnd.main`` does and talk to it under its own name.

``make_app`` passes the settings' host as the real bind address (as ``dnd.main`` does), so the
lifespan bind guard sees a proven loopback bind. ``local_client`` addresses requests to
``127.0.0.1:<port>``, a name on the Host allow-list; TestClient's default ``testserver`` is not
one, and the rule is not relaxed for tests.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dnd.app import create_app
from dnd.clock import AuthClock, Clock, utc_now, utc_now_iso
from dnd.config import Settings

VALID_OPTIONS: dict[str, object] = {"whisper": False, "players": 2, "view_mode": "per-child"}


def make_app(
    settings: Settings, clock: Clock = utc_now_iso, auth_now: AuthClock = utc_now
) -> FastAPI:
    return create_app(settings, clock=clock, bind_host=settings.host, auth_now=auth_now)


class FakeNow:
    """A controllable auth clock: starts at the real time (whole seconds) and only moves on
    :meth:`advance`."""

    def __init__(self) -> None:
        self.value = datetime.now(UTC).replace(microsecond=0)

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **delta: float) -> None:
        self.value += timedelta(**delta)


class FakeMonotonic:
    """A controllable monotonic clock for the rate limiters."""

    def __init__(self) -> None:
        self.value = 1000.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def open_session(client: TestClient, name: str = "Adventure 1") -> tuple[str, str]:
    """Create a campaign and open its first session through the real routes (parent client)."""
    response = client.post("/api/campaigns", json={"name": name})
    assert response.is_success, response.text
    cid = response.json()["id"]
    response = client.post(
        f"/api/campaigns/{cid}/sessions", json={"name": "Session 1", "options": VALID_OPTIONS}
    )
    assert response.is_success, response.text
    return cid, response.json()["id"]


def append_event(
    client: TestClient, cid: str, sid: str, event_type: str, data: dict[str, Any] | None = None
) -> Any:
    """Append through the app's engine on the app's own event loop (the production writer)."""
    assert client.portal is not None, "use the client as a context manager"
    engine = client.app.state.engine  # type: ignore[attr-defined]
    return client.portal.call(engine.append, cid, sid, event_type, data or {})


def local_base_url(app: Any) -> str:
    return f"http://127.0.0.1:{app.state.settings.port}"


def local_client(app: FastAPI, **kwargs: Any) -> TestClient:
    """A TestClient whose requests carry ``Host: 127.0.0.1:<the app's port>``."""
    return TestClient(app, base_url=local_base_url(app), **kwargs)
