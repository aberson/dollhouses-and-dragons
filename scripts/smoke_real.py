"""Exercise a fresh local app with one idea batch, standing action set, picture and summary call."""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from dnd.ai.claude_cli import ClaudeTextProvider
from dnd.ai.codex_cli import CodexImageProvider
from dnd.ai.prompts import STANDING_SCHEMA
from dnd.ai.providers import FakeImageProvider, FakeTextProvider, TextProvider
from dnd.app import create_app
from dnd.config import MAX_STORY_CHARS, Settings
from dnd.core.text import strip_controls
from dnd.storage.eventlog import read_event_log

EVIDENCE = Path(__file__).resolve().parents[1] / ".build-step"


class MeasuredText:
    def __init__(self, provider: TextProvider, name: str, timings: list[str]):
        self.provider = provider
        self.name = name
        self.timings = timings
        self.calls: set[str] = set()
        self.lock = threading.Lock()
        self.summary = ""
        self.failed = threading.Event()

    def claim(self, task: str) -> None:
        with self.lock:
            if task in self.calls:
                self.failed.set()
                raise RuntimeError(f"Unexpected second {task} call")
            self.calls.add(task)

    def generate(self, prompt, model, cancel, schema=None):
        task = "suggestion" if schema is not None else "summary"
        if schema == STANDING_SCHEMA:
            task = "standing set"
        self.claim(task)
        started = time.monotonic()
        try:
            result = self.provider.generate(prompt, model, cancel, schema)
            if not result.strip():
                raise ValueError("Empty provider reply")
            if task == "summary":
                self.summary = strip_controls(result)[:MAX_STORY_CHARS].rstrip()
            return result
        except Exception:
            self.failed.set()
            raise
        finally:
            elapsed = time.monotonic() - started
            self.timings.append(f"{task}: {self.name} {model}, {elapsed:.2f} seconds")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def cycle(root: Path, fake: bool, timings: list[str]) -> None:
    settings = Settings(data_dir=root)

    class SmokeFake(FakeTextProvider):
        def generate(self, prompt, model, cancel, schema=None):
            if schema == STANDING_SCHEMA:
                return '{"prompt":"Visit Rivlen?","choices":["Explore","Wait"]}'
            return super().generate(prompt, model, cancel, schema)

    story = (
        SmokeFake(
            reply='{"suggestions":[{"kind":"scene","title":"Yimbrel","detail":"A bell hums."}]}'
        )
        if fake
        else ClaudeTextProvider()
    )
    text = MeasuredText(story, "fake-text" if fake else "claude", timings)
    image = FakeImageProvider() if fake else CodexImageProvider()

    class SinglePicture:
        name = image.name

        def generate(self, prompt, job_dir, cancel):
            text.claim("picture")
            return image.generate(prompt, job_dir, cancel)

    app = create_app(
        settings,
        bind_host="127.0.0.1",
        image_provider=SinglePicture(),
        text_providers={"claude": text},
    )
    with TestClient(app, base_url="http://127.0.0.1:8420", client=("127.0.0.1", 50001)) as client:

        def call(method: str, path: str, body=None, *, child=False):
            headers = child_headers if child else None
            response = client.request(method, "/api" + path, json=body, headers=headers)
            response.raise_for_status()
            return response.json()

        token = call("POST", "/auth/pin/setup", {"pin": f"{secrets.randbelow(1000000):06d}"})[
            "token"
        ]
        client.headers["X-Dnd-Token"] = token
        cid = call("POST", "/campaigns", {"name": "Vimbrin"})["id"]
        sid = call(
            "POST",
            f"/campaigns/{cid}/sessions",
            {
                "name": "Yemvrel",
                "options": {"whisper": False, "players": 1, "view_mode": "per-child"},
            },
        )["id"]
        base = f"/sessions/{sid}"
        call("PUT", "/settings", {"pictures_paused": True, "suggest_interval_s": 600})
        call("POST", base + "/players", {"label": "Child A", "character_name": "Zomvrel"})
        code = call("POST", "/auth/pairing-codes", {"seat": "p1"})["code"]
        child_headers = {"X-Dnd-Token": call("POST", "/auth/pair", {"code": code})["token"]}
        call("POST", base + "/start")
        call("POST", base + "/suggest-now")
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            current = call("GET", "/sessions/current")
            cards, standing = current["suggestions"], current["suggested_set"]
            if cards and standing:
                break
            require(not text.failed.is_set(), "Suggestion provider failed")
            time.sleep(0.25)
        else:
            raise RuntimeError("Timed out waiting for a valid released suggestion")
        child_view = call("GET", "/child/view", child=True)
        require(
            "suggested_set" not in child_view and child_view["action_set"] is None,
            "Standing set visible before approval",
        )
        call("PUT", "/settings", {"suggestions_paused": True})
        call("POST", base + "/action-sets", standing)
        shown = call("GET", "/child/view", child=True)["action_set"]
        require(
            shown["prompt"] == standing["prompt"] and shown["choices"] == standing["choices"],
            "Approved standing set missing",
        )
        call("POST", base + f"/suggestions/{cards[0]['id']}/approve")
        call("PUT", "/settings", {"pictures_paused": False})
        started = time.monotonic()
        response = client.post("/api" + base + "/images/request")
        require(response.status_code == 202, "Picture request was not accepted")
        job = response.json()["job_id"]
        paths = app.state.engine.paths
        while time.monotonic() - started < 150:
            events = read_event_log(paths.events_file(cid, sid)).events
            outcome = next(
                (
                    e
                    for e in events
                    if e.type in ("image_ready", "image_failed") and e.data.get("job_id") == job
                ),
                None,
            )
            if outcome:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Timed out waiting for picture")
        timings.append(f"picture: {image.name}, {time.monotonic() - started:.2f} seconds")
        require(outcome.type == "image_ready", f"Picture failed: {outcome.data.get('reason')}")
        image_id = outcome.data["image_id"]
        url = f"/api/files/{cid}/{sid}/{image_id}"
        require(
            call("GET", "/child/view", child=True)["main_image_url"] is None,
            "Pending picture visible",
        )
        denied = client.get(url, headers=child_headers)
        require(denied.status_code == 403, "Pending file accessible to child")
        call("POST", base + f"/images/{image_id}/approve")
        view = call("GET", "/child/view", child=True)
        require(
            view["main_image_url"] == url and view["me"]["name"] == "Zomvrel",
            "Incorrect child view",
        )
        photo = client.get(url, headers=child_headers)
        require(
            photo.status_code == 200 and photo.content.startswith(bytes.fromhex("ffd8ff")),
            "Approved JPEG missing",
        )
        call("POST", base + "/end", None)
        require(not text.failed.is_set() and bool(text.summary), "Summary provider failed")
        require(
            paths.summary_file(cid, sid).read_text(encoding="utf-8") == text.summary,
            "Summary did not match provider",
        )
        require(
            client.get("/api/child/view", headers=child_headers).status_code == 401,
            "Child token still accepted",
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fake", action="store_true", help="validate the cycle with offline providers"
    )
    args = parser.parse_args()
    os.environ["DND_DISABLE_AUDIO"] = "1"
    root = Path(tempfile.gettempdir()) / ("dnd-smoke-" + uuid.uuid4().hex)
    root.mkdir()
    timings = []
    try:
        cycle(root, args.fake, timings)
        result = "PASS"
    except Exception as exc:
        result = f"FAIL: {type(exc).__name__}: {exc}"
    finally:
        shutil.rmtree(root)
    report = "\n".join([*timings, result]) + "\n"
    EVIDENCE.mkdir(exist_ok=True)
    (EVIDENCE / ("smoke-fake.txt" if args.fake else "smoke-real.txt")).write_text(
        report, encoding="utf-8"
    )
    print(report, end="")
    return int(result != "PASS")


if __name__ == "__main__":
    sys.exit(main())
