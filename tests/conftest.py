"""Shared fixtures. Every test runs against a temporary data directory, never the repo's data/."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dnd.app import create_app
from dnd.config import Settings
from dnd.game.engine import Engine
from dnd.storage.paths import DataPaths


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point DND_DATA_DIR at a temporary folder for every test, even ones that use defaults."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("DND_DATA_DIR", str(data_dir))
    monkeypatch.setenv("DND_DISABLE_AUDIO", "1")
    return data_dir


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
def settings(data_dir: Path) -> Settings:
    return Settings(data_dir=data_dir)


@pytest.fixture
def client(settings: Settings, fake_clock: Callable[[], str]) -> Iterator[TestClient]:
    app = create_app(settings, clock=fake_clock)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def valid_options() -> dict[str, object]:
    return {"whisper": True, "players": 2, "view_mode": "per-child"}
