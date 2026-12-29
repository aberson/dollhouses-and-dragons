"""Ports, paths and tunables: the one owner of these values.

Environment variables (all optional):

- ``DND_HOST``: server bind address (default ``127.0.0.1``).
- ``DND_PORT``: server port (default ``8420``). The Vite config reads it for its proxy target.
- ``DND_DEV_PORT``: Vite dev server port (default ``4420``). Read by ``frontend/vite.config.ts``.
- ``DND_LAN_IP``: the host's home-network address, used by later steps for the Origin allow-list.
- ``DND_DATA_DIR``: runtime data directory (default ``<repo>/data``). Tests point it at a
  temporary directory so they never write into the repository's ``data/``.
"""

from __future__ import annotations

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


@dataclass(frozen=True)
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    dev_port: int = DEFAULT_DEV_PORT
    lan_ip: str | None = None
    data_dir: Path = DEFAULT_DATA_DIR


def load_settings() -> Settings:
    """Build settings from the environment, falling back to the defaults above."""
    data_dir_raw = os.environ.get("DND_DATA_DIR")
    data_dir = Path(data_dir_raw) if data_dir_raw else DEFAULT_DATA_DIR
    lan_ip = os.environ.get("DND_LAN_IP") or None
    return Settings(
        host=os.environ.get("DND_HOST") or DEFAULT_HOST,
        port=_int_env("DND_PORT", DEFAULT_PORT),
        dev_port=_int_env("DND_DEV_PORT", DEFAULT_DEV_PORT),
        lan_ip=lan_ip,
        data_dir=data_dir.resolve(),
    )
