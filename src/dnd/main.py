"""Entry point: ``python -m dnd.main --host <address> --port <port>``.

Defaults come from :mod:`dnd.config` (loopback and ``DEFAULT_PORT``).

Startup order: create the auth tables, then run the bind guard, then start uvicorn. A
non-loopback ``--host`` with no parent PIN set exits with status
:data:`dnd.core.bind_guard.EXIT_LAN_BIND_REQUIRES_PIN` and the stable code
``lan_bind_requires_pin`` on standard error, before anything listens.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from dataclasses import replace

import uvicorn

from dnd.app import check_startup_bind, create_app
from dnd.config import WS_MAX_SIZE_BYTES, load_settings, parse_port
from dnd.core.bind_guard import EXIT_LAN_BIND_REQUIRES_PIN, BindGuardError
from dnd.db import db_path, init_db

log = logging.getLogger("dnd.main")


def _port_arg(raw: str) -> int:
    """argparse type for ``--port``: a whole number in 1-65535 (argparse reports the error)."""
    try:
        return parse_port(raw, "--port")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    settings = load_settings()
    parser = argparse.ArgumentParser(prog="dnd", description="dollhouses-and-dragons server")
    parser.add_argument("--host", default=settings.host, help="bind address (default loopback)")
    parser.add_argument("--port", type=_port_arg, default=settings.port, help="port (1-65535)")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    args = parse_args(argv)
    settings = replace(load_settings(), host=args.host, port=args.port)
    database = db_path(settings.data_dir)
    init_db(database)
    try:
        check_startup_bind(settings.host, database)
    except BindGuardError as exc:
        log.error("%s", exc)
        print(
            f"error: {exc.code}: set the parent PIN first at "
            f"http://127.0.0.1:{settings.port}/parent (start with --host 127.0.0.1)",
            file=sys.stderr,
        )
        sys.exit(EXIT_LAN_BIND_REQUIRES_PIN)
    # bind_host: the address uvicorn really binds, so the app's own lifespan guard and its Host
    # allow-list see the true bind address.
    app = create_app(settings, bind_host=settings.host)
    # proxy_headers=False: the peer address must come from the socket, never from
    # X-Forwarded-For (PIN setup is loopback-only and the PIN limiter is keyed by peer address).
    # ws_max_size: uvicorn refuses a larger WebSocket frame (close 1009) before buffering it.
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        workers=1,
        proxy_headers=False,
        ws_max_size=WS_MAX_SIZE_BYTES,
    )


if __name__ == "__main__":
    main()
