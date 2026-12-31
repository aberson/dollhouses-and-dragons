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
- ``DND_WS_PING_INTERVAL_SEC`` / ``DND_WS_PING_TIMEOUT_SEC``: WebSocket heartbeat cadence
  (defaults below; read by ``ws/heartbeat.py``).
- ``DND_IMAGE_PROVIDER``: ``codex`` (default; the Codex command-line tool) or ``fake`` (a
  built-in picture maker for development and tests, no tool needed).
- ``DND_WORK_DIR``: the folder that holds one fresh, empty folder per picture job (default
  ``<data dir>/image-jobs``). Leftover job folders in it are removed at startup.

A port variable that is not a whole number in 1-65535 is refused with a message naming it.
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
DEFAULT_PICTURE_INTERVAL_S: Final = 300
MIN_PICTURE_INTERVAL_S: Final = 30
MAX_PICTURE_INTERVAL_S: Final = 900
SETTING_LIMITS: Final = {
    "suggest_interval_s": {"min": 30, "max": 600, "default": SUGGEST_INTERVAL_DEFAULT_S},
    "drip_interval_s": {"min": 5, "max": 120, "default": DRIP_INTERVAL_DEFAULT_S},
    "suggestions_per_call": {"min": 1, "max": 6, "default": 4},
    "picture_interval_s": {
        "min": MIN_PICTURE_INTERVAL_S,
        "max": MAX_PICTURE_INTERVAL_S,
        "default": DEFAULT_PICTURE_INTERVAL_S,
    },
}
TEXT_MODEL_CHOICES: Final = (
    {"provider": "claude", "model": "haiku", "label": "Claude Haiku"},
    {"provider": "claude", "model": "sonnet", "label": "Claude Sonnet"},
    {"provider": "claude", "model": "opus", "label": "Claude Opus"},
    {"provider": "codex", "model": "gpt-6-luna", "label": "Codex Luna"},
    {"provider": "codex", "model": "gpt-6.2-astra", "label": "Codex Astra"},
)
TEXT_DEFAULTS: Final = {
    "suggest": {"provider": "claude", "model": "haiku"},
    "summary": {"provider": "claude", "model": "sonnet"},
}
MIN_PLAYERS: Final = 1
MAX_PLAYERS: Final = 8
MAX_NAME_LENGTH: Final = 100
MAX_STORY_CHARS: Final = 4096

# Pictures (plan sections 3, 4 and 8). Picture jobs run in the background, at most
# ``IMAGE_JOB_CONCURRENCY`` at once; a request is refused (409 ``image_queue_full``) while
# ``MAX_OPEN_IMAGE_JOBS`` jobs (running plus waiting) are open in the session.
MAX_REFERENCE_BYTES: Final = 15 * 1024 * 1024
MULTIPART_OVERHEAD_BYTES: Final = 8192
AVATAR_IMAGE_EDGE: Final = 512
READ_RETRY_DELAYS_S: Final = (0.1, 0.2, 0.4, 0.8, 1.5, 2.0)
PICTURE_TIMER_PERIOD_S: Final = 1
IMAGE_JOB_CONCURRENCY: Final = 2
# Room for the shelf's pre-generation (up to 12 pictures) plus scene pictures and avatars.
MAX_OPEN_IMAGE_JOBS: Final = 24
MAX_UNDECIDED_SHELF_PICTURES: Final = 12
LIVE_PICTURE_RESERVE: Final = 2
# One Codex picture call takes about 45 seconds; past this its whole process tree is killed.
CODEX_IMAGE_TIMEOUT_S: Final = 120.0
# Stored scene pictures: JPEG, at most this many pixels on the long side, at this quality.
SCENE_IMAGE_MAX_EDGE: Final = 1280
IMAGE_JPEG_QUALITY: Final = 85
# The provider's file is refused above these (decompression-bomb and size guards); the tool's
# normal output is about 1536x1024 and 3 MB.
MAX_SOURCE_IMAGE_PIXELS: Final = 40_000_000
MAX_SOURCE_IMAGE_BYTES: Final = 40 * 1024 * 1024
# The longest picture prompt sent to the tool (style rules and output rule included).
MAX_PICTURE_STYLE_CHARS: Final = 400
MAX_IMAGE_PROMPT_CHARS: Final = 2000
# At shutdown, how long to wait for running picture jobs to stop after their tools are killed.
IMAGE_JOB_SHUTDOWN_GRACE_S: Final = 20.0
IMAGE_PROVIDERS: Final[tuple[str, ...]] = ("codex", "fake")
DEFAULT_IMAGE_PROVIDER: Final = "codex"
WORK_DIRNAME: Final = "image-jobs"


MIN_PORT: Final = 1
MAX_PORT: Final = 65535

# WebSocket timing (``ws/heartbeat.py``). The server pings every interval; a connection silent
# for longer than the timeout is closed. The first message (``auth``) must arrive within the
# auth timeout. Override the first two with ``DND_WS_PING_INTERVAL_SEC`` and
# ``DND_WS_PING_TIMEOUT_SEC``.
WS_PING_INTERVAL_DEFAULT_S: Final = 20.0
WS_PING_TIMEOUT_DEFAULT_S: Final = 30.0
WS_AUTH_TIMEOUT_S: Final = 5.0
# The largest WebSocket frame uvicorn will read (``dnd.main`` passes it as ``ws_max_size``), so an
# unauthenticated peer cannot make the server buffer a multi-megabyte frame. It equals the worst
# case of the 4,096-character message cap of ``ws/server.py`` (4,096 characters of 4 UTF-8 bytes
# each), with no headroom and none needed: every message within the character cap fits in one
# frame and reaches the server's own 1009 check, and a larger frame is refused by uvicorn (also
# 1009). A test keeps it at least that large.
WS_MAX_SIZE_BYTES: Final = 16 * 1024
# Connection caps for ``/ws``: sockets that have not yet sent a valid auth message, and all
# sockets. Over either cap the handshake is refused with close code 1013 (try again later).
WS_MAX_UNAUTHENTICATED: Final = 16
WS_MAX_CONNECTIONS: Final = 64
# One non-loopback peer (keyed like the PIN limiter: IPv4 by address, IPv6 by /64) may hold at
# most this many unauthenticated sockets, so one LAN device cannot fill the global cap alone.
WS_MAX_UNAUTHENTICATED_PER_PEER: Final = 4
# Slots only loopback peers (the parent on the host computer) may use: non-loopback peers
# together get at most ``WS_MAX_UNAUTHENTICATED - WS_LOOPBACK_RESERVED_UNAUTHENTICATED``
# unauthenticated sockets and ``WS_MAX_CONNECTIONS - WS_LOOPBACK_RESERVED_CONNECTIONS`` in all;
# loopback may use the reserve plus any free slot.
WS_LOOPBACK_RESERVED_UNAUTHENTICATED: Final = 4
WS_LOOPBACK_RESERVED_CONNECTIONS: Final = 8
# Signed-in sockets one token may hold at once (a parent page or a child screen opened in a few
# tabs), so one token cannot fill the total cap; the next is closed with 1013.
WS_MAX_CONNECTIONS_PER_TOKEN: Final = 4


def parse_port(raw: str, name: str) -> int:
    """``raw`` as a port number, or ``ValueError`` naming ``name`` (a variable or option)."""
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(
            f"{name} must be a port number between {MIN_PORT} and {MAX_PORT}, not {raw!r}"
        ) from None
    if not MIN_PORT <= value <= MAX_PORT:
        raise ValueError(
            f"{name} must be a port number between {MIN_PORT} and {MAX_PORT}, not {value}"
        )
    return value


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return parse_port(raw, name)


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
    image_provider: str = DEFAULT_IMAGE_PROVIDER
    # None: ``<data_dir>/image-jobs`` (see :meth:`resolved_work_dir`).
    work_dir: Path | None = None

    def resolved_work_dir(self) -> Path:
        """The folder holding the per-job folders (absolute)."""
        base = self.work_dir if self.work_dir is not None else self.data_dir / WORK_DIRNAME
        return base.resolve()


def _image_provider_env(name: str) -> str:
    raw = (os.environ.get(name) or "").strip().lower()
    if raw == "":
        return DEFAULT_IMAGE_PROVIDER
    if raw not in IMAGE_PROVIDERS:
        raise ValueError(f"{name} must be one of {', '.join(IMAGE_PROVIDERS)}, not {raw!r}")
    return raw


def load_settings() -> Settings:
    """Build settings from the environment, falling back to the defaults above."""
    data_dir_raw = os.environ.get("DND_DATA_DIR")
    data_dir = Path(data_dir_raw) if data_dir_raw else DEFAULT_DATA_DIR
    lan_ip = _lan_ip_env("DND_LAN_IP")
    dist_raw = os.environ.get("DND_FRONTEND_DIST")
    frontend_dist = Path(dist_raw) if dist_raw else DEFAULT_FRONTEND_DIST
    work_raw = os.environ.get("DND_WORK_DIR")
    return Settings(
        host=os.environ.get("DND_HOST") or DEFAULT_HOST,
        port=_int_env("DND_PORT", DEFAULT_PORT),
        dev_port=_int_env("DND_DEV_PORT", DEFAULT_DEV_PORT),
        lan_ip=lan_ip,
        data_dir=data_dir.resolve(),
        frontend_dist=frontend_dist.resolve(),
        image_provider=_image_provider_env("DND_IMAGE_PROVIDER"),
        work_dir=Path(work_raw).resolve() if work_raw else None,
    )
