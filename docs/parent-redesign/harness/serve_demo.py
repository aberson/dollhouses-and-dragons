"""Demo server for usability walk-throughs: the real app with canned AI replies.

Usage (PowerShell or Git Bash, from the repository root):

    uv run python docs/parent-redesign/harness/serve_demo.py --port 8441 --data <scratch folder>

What is real: every route, page, WebSocket, approval gate, storage and auth path.
What is canned: text suggestions (a rotating set of invented, gentle suggestions), the session
summary, and pictures (the built-in fake picture maker). The microphone is off; feed speech with
POST /api/sessions/{sid}/transcript/replay {campaign_id, text} (parent token, loopback only).
A picture takes PICTURE_DELAY seconds, so the waiting state can be seen (default 8; the real
tool takes about 50).

Nothing here touches the real ``data`` folder: --data is required.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import uvicorn


def _card(kind: str, title: str, detail: str, choices: list[str] | None = None) -> dict[str, Any]:
    return {"kind": kind, "title": title, "detail": detail, "choices": choices, "seat": None}


PLAY_BATCHES: list[list[dict[str, Any]]] = [
    [
        _card(
            "scene",
            "The Jellybean Bridge",
            "A wobbly bridge made of giant jellybeans crosses a fizzy lemonade river.",
        ),
        _card(
            "npc",
            "Bramble the Snail",
            "A very slow, very polite snail who guards the bridge and loves riddles.",
        ),
        _card(
            "action_set",
            "How do you cross the bridge?",
            "The bridge wobbles when anyone steps on it.",
            ["Tiptoe across", "Bounce across", "Ask the snail"],
        ),
        _card(
            "activity",
            "Answer the snail's riddle",
            "Bramble asks: what has a shell and carries its house?",
        ),
    ],
    [
        _card(
            "enemy",
            "Grumble the Sock Goblin",
            "A silly goblin who steals left socks and giggles when tickled.",
        ),
        _card(
            "action_set",
            "The goblin has your sock! What now?",
            "Grumble waves the sock and dances.",
            ["Tickle him", "Offer a trade", "Sing a song", "Sneak behind"],
        ),
        _card(
            "scene",
            "The Pillow Fort Castle",
            "Towers of pillows with a blanket drawbridge and a moat of marbles.",
        ),
        _card(
            "activity",
            "Build a sock catapult",
            "Use spoons and rubber bands to launch socks over the wall.",
        ),
    ],
    [
        _card(
            "npc",
            "Queen Marmalade",
            "A cat in a paper crown who rules the pillow fort and wants a nap.",
        ),
        _card(
            "action_set",
            "The queen is sleepy. What do you do?",
            "She yawns on her throne.",
            ["Sing a lullaby", "Bring her milk"],
        ),
        _card(
            "scene",
            "The Glow-worm Cave",
            "A cave lit by friendly glow-worms that hum little tunes.",
        ),
        _card("activity", "Follow the humming", "The glow-worms hum louder near the hidden door."),
    ],
]
CHARACTER_NAMES = [
    ("Pip the Brave Mouse", "A tiny mouse with a thimble helmet and a toothpick sword."),
    ("Luna Sparklehoof", "A small unicorn who leaves glitter footprints."),
    ("Sir Wobble", "A knight made of jelly who never falls over for long."),
    ("Captain Fizz", "A pirate otter with a lemonade bottle telescope."),
]


class DemoTextProvider:
    """Canned replies shaped like the real ones. Thread-safe; ignores the model name."""

    def __init__(self, delay: float) -> None:
        self._delay = delay
        self._batches = itertools.cycle(PLAY_BATCHES)
        self._lock = threading.Lock()

    def generate(
        self, prompt: str, model: str, cancel: threading.Event, schema: dict[str, Any] | None = None
    ) -> str:
        cancel.wait(self._delay)
        if prompt.startswith("Suggest exactly one action set"):
            return json.dumps(
                {"prompt": "Explore Rivlen?", "choices": ["Look around", "Ask a friend"]}
            )
        if prompt.startswith("Summarize the adventure"):
            return (
                "The heroes crossed the Jellybean Bridge, answered Bramble the Snail's riddle and "
                "got a sock back from Grumble the Sock Goblin by tickling him. Queen Marmalade "
                "invited them to the Pillow Fort Castle for next time."
            )
        if "Allowed kinds for this session: character." in prompt:
            rows = [
                {
                    "kind": "character",
                    "title": name,
                    "detail": detail,
                    "choices": None,
                    "seat": f"p{i + 1}",
                }
                for i, (name, detail) in enumerate(CHARACTER_NAMES)
            ]
            return json.dumps({"suggestions": rows})
        with self._lock:
            batch = next(self._batches)
        return json.dumps({"suggestions": batch})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--data", type=Path, required=True, help="scratch data folder")
    parser.add_argument("--text-delay", type=float, default=2.0)
    parser.add_argument("--picture-delay", type=float, default=8.0)
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    os.environ["DND_DATA_DIR"] = str(args.data.resolve())
    os.environ["DND_IMAGE_PROVIDER"] = "fake"
    os.environ["DND_DISABLE_AUDIO"] = "1"

    from dnd.app import create_app, default_image_provider
    from dnd.config import WS_MAX_SIZE_BYTES, load_settings
    from dnd.db import db_path, init_db

    settings = replace(load_settings(), host="127.0.0.1", port=args.port)
    init_db(db_path(settings.data_dir))
    inner = default_image_provider(settings)

    class SlowImages:
        """The fake picture maker, slowed so the waiting state is visible."""

        def __getattr__(self, name: str) -> Any:
            attr = getattr(inner, name)
            if name != "generate" or not callable(attr):
                return attr

            def slow(prompt: str, job_dir: Path, cancel: threading.Event) -> Path:
                cancel.wait(args.picture_delay)
                return attr(prompt, job_dir, cancel)

            return slow

    text = DemoTextProvider(args.text_delay)
    app = create_app(
        settings,
        bind_host="127.0.0.1",
        image_provider=SlowImages(),  # type: ignore[arg-type]
        text_providers={"claude": text, "codex": text},  # type: ignore[dict-item]
    )
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        workers=1,
        proxy_headers=False,
        ws_max_size=WS_MAX_SIZE_BYTES,
    )


if __name__ == "__main__":
    main()
