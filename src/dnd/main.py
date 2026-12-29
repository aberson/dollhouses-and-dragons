"""Entry point: ``python -m dnd.main --host <address> --port <port>``.

Defaults come from :mod:`dnd.config` (loopback and ``DEFAULT_PORT``).
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
from dataclasses import replace

import uvicorn

from dnd.app import create_app
from dnd.config import load_settings


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    settings = load_settings()
    parser = argparse.ArgumentParser(prog="dnd", description="dollhouses-and-dragons server")
    parser.add_argument("--host", default=settings.host, help="bind address (default loopback)")
    parser.add_argument("--port", type=int, default=settings.port, help="port")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    args = parse_args(argv)
    settings = replace(load_settings(), host=args.host, port=args.port)
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, workers=1)


if __name__ == "__main__":
    main()
