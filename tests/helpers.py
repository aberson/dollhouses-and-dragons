"""Test helpers: build the app the way ``dnd.main`` does and talk to it under its own name.

``make_app`` passes the settings' host as the real bind address (as ``dnd.main`` does), so the
lifespan bind guard sees a proven loopback bind. ``local_client`` addresses requests to
``127.0.0.1:<port>``, a name on the Host allow-list; TestClient's default ``testserver`` is not
one, and the rule is not relaxed for tests.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dnd.app import create_app
from dnd.clock import Clock, utc_now_iso
from dnd.config import Settings


def make_app(settings: Settings, clock: Clock = utc_now_iso) -> FastAPI:
    return create_app(settings, clock=clock, bind_host=settings.host)


def local_base_url(app: Any) -> str:
    return f"http://127.0.0.1:{app.state.settings.port}"


def local_client(app: FastAPI, **kwargs: Any) -> TestClient:
    """A TestClient whose requests carry ``Host: 127.0.0.1:<the app's port>``."""
    return TestClient(app, base_url=local_base_url(app), **kwargs)
