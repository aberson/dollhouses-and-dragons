"""Ports, paths and tunables: the one owner of these values.

Environment variables (all optional):

- ``DND_HOST``: server bind address (default ``127.0.0.1``).
- ``DND_PORT``: server port (default ``8420``). The Vite config reads it for its proxy target.
- ``DND_DEV_PORT``: Vite dev server port (default ``4420``). Read by ``frontend/vite.config.ts``.
- ``DND_LAN_IP``: the host's home-network IP address. Requests addressed to it (with the server
  port) pass the Host allow-list (``api/host_guard.py``); the WebSocket Origin allow-list reuses
  it. Must be a specific IP address.
- ``DND_DATA_DIR``: runtime data directory (default ``<repo>/data``). Tests point it at a
  temporary directory so they never write into the repository's ``data/``.
- ``DND_FRONTEND_DIST``: the built frontend served by the app (default ``<repo>/frontend/dist``,
  produced by ``npm run build``). When it does not exist the API still runs and the page routes
  answer 404 ``frontend_not_built``.
"""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

DEFAULT_HOST: Final = "127.0.0.1"
DEFAULT_PORT: Final = 8420
DEFAULT_DEV_PORT: Final = 4420

# Repository root: src/dnd/config.py -> parents[2].
REPO_ROOT: Final = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR: Final = REPO_ROOT / "data"
DEFAULT_FRONTEND_DIST: Final = REPO_ROOT / "frontend" / "dist"

# Game tunables (section 4 of the plan). The two pacing intervals are defaults: a later step adds
# a settings store that lets the parent adjust them and falls back to these values.
SUGGEST_INTERVAL_DEFAULT_S: Final = 60
DRIP_INTERVAL_DEFAULT_S: Final = 15
SUGGESTION_TTL_S: Final = 120
DEFAULT_PICTURE_INTERVAL_S: Final = 60
MIN_PLAYERS: Final = 1
MAX_PLAYERS: Final = 8
MAX_NAME_LENGTH: Final = 100


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw)
    if not 1 <= value <= 65535:
        raise ValueError(f"{name} must be a port number between 1 and 65535")
    return value


def _lan_ip_env(name: str) -> str | None:
    raw = (os.environ.get(name) or "").strip()
    if raw == "":
        return None
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an IP address") from exc
    if ip.is_unspecified:
        raise ValueError(f"{name} must be a specific address, not {raw}")
    return ip.compressed


@dataclass(frozen=True)
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    dev_port: int = DEFAULT_DEV_PORT
    lan_ip: str | None = None
    data_dir: Path = DEFAULT_DATA_DIR
    frontend_dist: Path = DEFAULT_FRONTEND_DIST


def load_settings() -> Settings:
    """Build settings from the environment, falling back to the defaults above."""
    data_dir_raw = os.environ.get("DND_DATA_DIR")
    data_dir = Path(data_dir_raw) if data_dir_raw else DEFAULT_DATA_DIR
    lan_ip = _lan_ip_env("DND_LAN_IP")
    dist_raw = os.environ.get("DND_FRONTEND_DIST")
    frontend_dist = Path(dist_raw) if dist_raw else DEFAULT_FRONTEND_DIST
    return Settings(
        host=os.environ.get("DND_HOST") or DEFAULT_HOST,
        port=_int_env("DND_PORT", DEFAULT_PORT),
        dev_port=_int_env("DND_DEV_PORT", DEFAULT_DEV_PORT),
        lan_ip=lan_ip,
        data_dir=data_dir.resolve(),
        frontend_dist=frontend_dist.resolve(),
    )
