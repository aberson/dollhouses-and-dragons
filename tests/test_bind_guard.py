"""The bind guard on the real startup path (``python -m dnd.main``) and in the app lifespan.

Test names carry the id of the coverage case they prove. No test here ever lets the server bind a
non-loopback address: uvicorn.run is replaced in-process, and the one subprocess test uses a
documentation-only address (192.0.2.10) that the guard refuses before anything listens.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from dnd import main as main_module
from dnd.app import create_app
from dnd.config import Settings
from dnd.core.bind_guard import (
    EXIT_LAN_BIND_REQUIRES_PIN,
    BindGuardError,
    check_bind_safe,
    is_loopback,
)
from dnd.core.pin import set_pin_hash
from dnd.db import connect, db_path, init_db
from helpers import local_client

# Boundary spellings for the exact-match rule; the main()/subprocess/lifespan tests below run
# the real startup path.
NON_LOOPBACK: list[str | None] = ["0.0.0.0", "::", "", "LOCALHOST", "127.0.0.1 ", "[::1]", None]
LOOPBACK = ["127.0.0.1", "::1", "localhost"]


class RunRecorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, app: Any, **kwargs: Any) -> None:
        self.calls.append({"app": app, **kwargs})


@pytest.fixture
def fake_run(monkeypatch: pytest.MonkeyPatch) -> RunRecorder:
    recorder = RunRecorder()
    monkeypatch.setattr(main_module.uvicorn, "run", recorder)
    return recorder


def _set_pin(data_dir: Path) -> None:
    path = db_path(data_dir)
    init_db(path)
    conn = connect(path)
    try:
        set_pin_hash(conn, "97531864")
    finally:
        conn.close()


# --- unit: the copied guard ----------------------------------------------------------------------


@pytest.mark.parametrize("host", NON_LOOPBACK)
def test_c1_guard_refuses_non_loopback_without_pin(host: str | None) -> None:
    assert not is_loopback(host)
    with pytest.raises(BindGuardError) as info:
        check_bind_safe(host, pin_set=False)
    assert info.value.code == "lan_bind_requires_pin"
    assert "lan_bind_requires_pin" in str(info.value)


@pytest.mark.parametrize("host", LOOPBACK)
def test_c1_guard_allows_loopback_without_pin(host: str) -> None:
    assert is_loopback(host)
    check_bind_safe(host, pin_set=False)


@pytest.mark.parametrize("host", ["0.0.0.0", None])
def test_c2_guard_allows_any_host_with_pin(host: str | None) -> None:
    check_bind_safe(host, pin_set=True)


# --- the real entry point: dnd.main.main(argv) ---------------------------------------------------


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.20", "", "my-computer"])
def test_c1_main_exits_with_stable_code_before_listening(
    host: str, fake_run: RunRecorder, data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as info:
        main_module.main(["--host", host, "--port", "8420"])
    assert info.value.code == EXIT_LAN_BIND_REQUIRES_PIN
    assert "lan_bind_requires_pin" in capsys.readouterr().err
    assert fake_run.calls == []  # uvicorn never started
    assert (data_dir / "app.db").is_file()  # the guard read the configured database


def test_c1_main_reads_host_from_environment(
    fake_run: RunRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DND_HOST", "0.0.0.0")
    with pytest.raises(SystemExit) as info:
        main_module.main([])
    assert info.value.code == EXIT_LAN_BIND_REQUIRES_PIN
    assert fake_run.calls == []


@pytest.mark.parametrize("host", LOOPBACK)
def test_c1_main_starts_on_loopback_without_pin(host: str, fake_run: RunRecorder) -> None:
    main_module.main(["--host", host, "--port", "8421"])
    assert len(fake_run.calls) == 1
    call = fake_run.calls[0]
    assert (call["host"], call["port"], call["workers"]) == (host, 8421, 1)
    # Peer addresses must come from the socket, never from X-Forwarded-For.
    assert call["proxy_headers"] is False
    # The app is told the address uvicorn really binds (its lifespan guard and Host allow-list).
    assert call["app"].state.bind_host == host


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20"])
def test_c2_main_starts_on_lan_host_once_pin_is_set(
    host: str, fake_run: RunRecorder, data_dir: Path
) -> None:
    _set_pin(data_dir)
    main_module.main(["--host", host, "--port", "8420"])
    assert len(fake_run.calls) == 1
    assert fake_run.calls[0]["host"] == host
    assert fake_run.calls[0]["proxy_headers"] is False


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_c1_python_m_dnd_main_exits_with_stable_code(data_dir: Path) -> None:
    env = {**os.environ, "DND_DATA_DIR": str(data_dir), "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "-m", "dnd.main", "--host", "192.0.2.10", "--port", str(_free_port())],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == EXIT_LAN_BIND_REQUIRES_PIN, result.stderr
    assert "lan_bind_requires_pin" in result.stderr
    assert "Uvicorn running" not in result.stderr


# --- defense in depth: the app lifespan runs the same guard --------------------------------------


def test_c1_app_lifespan_refuses_non_loopback_without_pin(
    data_dir: Path, fake_clock: Callable[[], str]
) -> None:
    settings = Settings(host="0.0.0.0", data_dir=data_dir)
    app = create_app(settings, clock=fake_clock, bind_host=settings.host)
    with pytest.raises(BindGuardError, match="lan_bind_requires_pin"), local_client(app):
        pass


@pytest.mark.parametrize("make", ["explicit_settings", "factory"])
def test_c1_app_lifespan_fails_closed_when_the_bind_is_unknown(
    make: str, data_dir: Path, fake_clock: Callable[[], str], frontend_dist: Path
) -> None:
    # Another runner (`uvicorn dnd.app:create_app --factory --host 0.0.0.0`) never says what it
    # binds, so even a loopback-looking DND_HOST does not let the app start without a PIN.
    if make == "factory":
        app = create_app()
    else:
        app = create_app(Settings(data_dir=data_dir, frontend_dist=frontend_dist))
    with pytest.raises(BindGuardError, match="lan_bind_requires_pin") as info, local_client(app):
        pass
    assert info.value.host is None
    assert "dnd.main" in str(info.value)


def test_c2_app_lifespan_allows_non_loopback_or_unknown_bind_with_pin(
    data_dir: Path, fake_clock: Callable[[], str]
) -> None:
    _set_pin(data_dir)
    settings = Settings(host="0.0.0.0", data_dir=data_dir)
    for bind_host in ("0.0.0.0", None):
        app = create_app(settings, clock=fake_clock, bind_host=bind_host)
        with local_client(app) as test_client:
            assert test_client.get("/api/auth/status").json() == {"pin_set": True}
