"""Replay a text file into the parent-only pipeline of the running local app."""

from __future__ import annotations

import argparse
import getpass
import math
import time
from pathlib import Path

import httpx

from dnd.config import load_settings


def replay(client: httpx.Client, lines: list[str], minutes: float) -> None:
    current = client.get("/api/sessions/current")
    current.raise_for_status()
    view = current.json()
    cid, sid = view["campaign"]["id"], view["session"]["id"]
    interval = minutes * 60 / max(1, len(lines) - 1)
    start = time.monotonic()
    for index, line in enumerate(lines):
        time.sleep(max(0, start + index * interval - time.monotonic()))
        response = client.post(
            f"/api/sessions/{sid}/transcript/replay", json={"campaign_id": cid, "text": line}
        )
        response.raise_for_status()
    print(f"Replayed {len(lines)} lines.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--minutes", type=float, default=15)
    args = parser.parse_args()
    if not math.isfinite(args.minutes * 60) or args.minutes < 0:
        parser.error("--minutes must be finite and nonnegative")
    lines = [
        line.strip()
        for line in args.file.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    if not lines or any(len(line) > 4096 for line in lines):
        parser.error("provide nonblank transcript lines of at most 4096 characters")
    base = f"http://127.0.0.1:{load_settings().port}"
    with httpx.Client(base_url=base, trust_env=False) as client:
        login = client.post("/api/auth/pin/login", json={"pin": getpass.getpass("Parent PIN: ")})
        login.raise_for_status()
        client.headers["X-Dnd-Token"] = login.json()["token"]
        replay(client, lines, args.minutes)


if __name__ == "__main__":
    main()
