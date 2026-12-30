"""Configuration: the data directory comes from the environment; ports live in config.py."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from dnd import config
from dnd.app import create_app
from dnd.config import load_settings
from dnd.main import parse_args

VITE_CONFIG = config.REPO_ROOT / "frontend" / "vite.config.ts"


def test_c16_data_dir_comes_from_environment(data_dir: Path) -> None:
    settings = load_settings()
    assert settings.data_dir == data_dir.resolve()
    assert settings.data_dir != config.DEFAULT_DATA_DIR
    app = create_app()
    assert app.state.engine.paths.data_dir == data_dir.resolve()


def test_c16_default_data_dir_is_repo_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DND_DATA_DIR")
    assert load_settings().data_dir == config.REPO_ROOT / "data"


def test_c17_port_defaults_and_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DND_PORT", "DND_DEV_PORT", "DND_HOST", "DND_LAN_IP"):
        monkeypatch.delenv(name, raising=False)
    settings = load_settings()
    assert (settings.host, settings.port, settings.dev_port) == ("127.0.0.1", 8420, 4420)
    assert settings.lan_ip is None
    monkeypatch.setenv("DND_PORT", "9000")
    monkeypatch.setenv("DND_DEV_PORT", "5000")
    monkeypatch.setenv("DND_LAN_IP", "192.168.1.20")
    settings = load_settings()
    assert (settings.port, settings.dev_port, settings.lan_ip) == (9000, 5000, "192.168.1.20")
    monkeypatch.setenv("DND_PORT", "70000")
    with pytest.raises(ValueError):
        load_settings()


def test_c17_server_defaults_to_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DND_PORT", "DND_HOST"):
        monkeypatch.delenv(name, raising=False)
    args = parse_args([])
    assert (args.host, args.port) == ("127.0.0.1", 8420)


def test_c17_c31_vite_ports_match_config() -> None:
    """Vite's fallback ports equal config.py's; frontend/src/viteConfig.test.ts evaluates it."""
    text = VITE_CONFIG.read_text(encoding="utf-8")
    backend = re.search(r"DEFAULT_BACKEND_PORT\s*=\s*(\d+)", text)
    dev = re.search(r"DEFAULT_DEV_PORT\s*=\s*(\d+)", text)
    assert backend and int(backend.group(1)) == config.DEFAULT_PORT
    assert dev and int(dev.group(1)) == config.DEFAULT_DEV_PORT
    # C31: those defaults are what the dev server and its proxies really use. The Host
    # allow-list admits loopback names with config's dev port because the proxy forwards the
    # browser's Host (dev server address) to the backend (proxy target).
    assert re.search(r'const backendPort = portFromEnv\("DND_PORT", DEFAULT_BACKEND_PORT\)', text)
    assert re.search(r'const devPort = portFromEnv\("DND_DEV_PORT", DEFAULT_DEV_PORT\)', text)
    assert re.search(r"const backend = `http://127\.0\.0\.1:\$\{backendPort\}`;", text)
    assert re.search(r'host: "127\.0\.0\.1",\s*port: devPort,', text)
    assert re.search(r'"/api": \{ target: backend,', text)
    assert re.search(r'"/ws": \{ target: backend\.replace\("http://", "ws://"\), ws: true', text)


def test_pacing_defaults() -> None:
    assert config.SUGGEST_INTERVAL_DEFAULT_S == 60
    assert config.DRIP_INTERVAL_DEFAULT_S == 15
    assert config.SUGGESTION_TTL_S == 120
