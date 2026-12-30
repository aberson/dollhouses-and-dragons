"""Shared fixtures. Every test runs against a temporary data directory, never the repo's data/."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dnd.config import Settings
from dnd.core.auth import TOKEN_HEADER, TokenScope, issue_token
from dnd.db import connect
from dnd.game.engine import Engine
from dnd.storage.paths import DataPaths
from helpers import local_client, make_app


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point DND_DATA_DIR at a temporary folder for every test, even ones that use defaults."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("DND_DATA_DIR", str(data_dir))
    monkeypatch.setenv("DND_DISABLE_AUDIO", "1")
    monkeypatch.setenv("DND_IMAGE_PROVIDER", "fake")
    monkeypatch.setenv("DND_TEXT_PROVIDER", "fake")
    return data_dir


@pytest.fixture(autouse=True)
def _real_codex_is_never_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """No automated test may reach the real picture tool: the Codex adapter's PATH lookup finds
    nothing unless a test points it at a stand-in script."""
    import dnd.ai.codex_cli as codex_cli

    monkeypatch.setattr(codex_cli, "_which", lambda name: None)


@pytest.fixture
def data_dir(_isolated_data_dir: Path) -> Path:
    return _isolated_data_dir


@pytest.fixture
def fake_clock() -> Callable[[], str]:
    counter = itertools.count(1)

    def clock() -> str:
        n = next(counter)
        return f"2026-01-01T00:{n // 60 % 60:02d}:{n % 60:02d}.000Z"

    return clock


@pytest.fixture
def paths(data_dir: Path) -> DataPaths:
    return DataPaths(data_dir)


@pytest.fixture
def engine(paths: DataPaths, fake_clock: Callable[[], str]) -> Engine:
    return Engine(paths, clock=fake_clock)


@pytest.fixture
def frontend_dist(tmp_path: Path) -> Path:
    """A frontend dist folder that does not exist unless a test builds one there."""
    return tmp_path / "dist"


@pytest.fixture
def settings(data_dir: Path, frontend_dist: Path) -> Settings:
    return Settings(data_dir=data_dir, frontend_dist=frontend_dist)


def issue_parent_token(client: TestClient, scope: TokenScope = TokenScope.parent) -> str:
    """Mint a token straight into the app's auth database (no PIN round trip)."""
    conn = connect(client.app.state.db_path)  # type: ignore[attr-defined]
    try:
        return issue_token(conn, scope).token
    finally:
        conn.close()


AuthorizeFn = Callable[[TestClient], TestClient]


@pytest.fixture
def authorize() -> AuthorizeFn:
    """Give a started TestClient a parent token on every request (the header the frontend uses)."""

    def apply(test_client: TestClient) -> TestClient:
        test_client.headers[TOKEN_HEADER] = issue_parent_token(test_client)
        return test_client

    return apply


@pytest.fixture
def anon_client(settings: Settings, fake_clock: Callable[[], str]) -> Iterator[TestClient]:
    """A client with no token, connecting from a non-loopback peer ("testclient")."""
    app = make_app(settings, fake_clock)
    with local_client(app) as test_client:
        yield test_client


@pytest.fixture
def client(
    settings: Settings, fake_clock: Callable[[], str], authorize: AuthorizeFn
) -> Iterator[TestClient]:
    """A client signed in as the parent."""
    app = make_app(settings, fake_clock)
    with local_client(app) as test_client:
        yield authorize(test_client)


@pytest.fixture
def valid_options() -> dict[str, object]:
    return {"whisper": True, "players": 2, "view_mode": "per-child"}
