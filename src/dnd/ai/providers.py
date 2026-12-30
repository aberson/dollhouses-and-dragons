"""Provider interfaces and their fakes.

``ImageProvider`` (Step 6): make one picture from a prompt inside a fresh, empty job folder and
return the path of the file it made there. The call is blocking and runs in a worker thread; it
must stop soon after ``cancel`` is set. Every failure is an :class:`ImageProviderError` with a
short stable ``reason`` (it becomes the ``image_failed`` event's ``reason``). The Codex adapter is
``ai/codex_cli.py``; :class:`FakeImageProvider` is the one every automated test uses.

Text providers return a reply from the selected model; tests use a scripted fake.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol

from PIL import Image

# ``image_failed`` reasons a provider may give (the job queue adds its own: see image_jobs.py).
REASON_TOOL_MISSING: Final = "tool_missing"
REASON_TOOL_FAILED: Final = "tool_failed"
REASON_TIMEOUT: Final = "timeout"
REASON_CANCELLED: Final = "cancelled"
REASON_NO_PICTURE: Final = "no_picture"


class ImageProviderError(Exception):
    """A picture could not be made. ``reason`` is a short stable word for the event log."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class ImageProvider(Protocol):
    """Makes one picture; see the module docstring."""

    name: str

    def generate(self, prompt: str, job_dir: Path, cancel: threading.Event) -> Path:
        """Make a picture for ``prompt`` inside ``job_dir`` and return its path (blocking)."""
        ...


@dataclass
class FakeImageProvider:
    """A picture maker for tests and development: no tool, no network.

    Each call writes a PNG (``size`` pixels, a different colour each call so two pictures never
    share a hash) into the job folder. ``behaviour`` may replace the default for a test:
    ``"ok"``, ``"fail"`` (an :class:`ImageProviderError`), ``"timeout"``, ``"crash"`` (an
    unexpected exception), ``"not_a_picture"`` (writes a text file), ``"outside"`` (returns a
    picture written outside the job folder: in ``outside_dir`` when set, else next to it),
    ``"block"`` (waits for ``release`` or ``cancel``, then behaves as ``"ok"`` or
    ``"cancelled"``). ``prompts`` records every prompt,
    ``job_dirs`` every job folder with whether it was empty; ``running``/``max_running`` count
    concurrent calls.
    """

    size: tuple[int, int] = (1536, 1024)
    behaviour: str = "ok"
    name: str = "fake"
    prompts: list[str] = field(default_factory=list)
    job_dirs: list[tuple[Path, bool]] = field(default_factory=list)
    release: threading.Event = field(default_factory=threading.Event)
    started: threading.Semaphore = field(default_factory=lambda: threading.Semaphore(0))
    running: int = 0
    max_running: int = 0
    before_return: Callable[[Path], None] | None = None
    outside_dir: Path | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _count: int = 0

    def generate(self, prompt: str, job_dir: Path, cancel: threading.Event) -> Path:
        with self._lock:
            self.prompts.append(prompt)
            self.job_dirs.append((job_dir, not any(job_dir.iterdir())))
            self._count += 1
            count = self._count
            self.running += 1
            self.max_running = max(self.max_running, self.running)
        self.started.release()
        try:
            return self._make(count, job_dir, cancel)
        finally:
            with self._lock:
                self.running -= 1

    def _make(self, count: int, job_dir: Path, cancel: threading.Event) -> Path:
        behaviour = self.behaviour
        if behaviour == "block":
            while not self.release.wait(0.02):
                if cancel.is_set():
                    raise ImageProviderError(REASON_CANCELLED, "the picture job was cancelled")
            behaviour = "ok"
        if behaviour == "fail":
            raise ImageProviderError(REASON_TOOL_FAILED, "the fake picture tool failed")
        if behaviour == "timeout":
            raise ImageProviderError(REASON_TIMEOUT, "the fake picture tool timed out")
        if behaviour == "crash":
            raise RuntimeError("the fake picture tool crashed")
        if behaviour == "outside":
            folder = self.outside_dir if self.outside_dir is not None else job_dir.parent
            target = folder / f"{job_dir.parent.name}-outside.png"
            Image.new("RGB", (64, 64), (1, 2, 3)).save(target, format="PNG")
            return target
        if behaviour == "not_a_picture":
            target = job_dir / "picture.png"
            target.write_text("this is not a picture", encoding="utf-8")
            return target
        colour = ((count * 53) % 256, (count * 97) % 256, (count * 151) % 256)
        target = job_dir / "picture.png"
        Image.new("RGB", self.size, colour).save(target, format="PNG")
        if self.before_return is not None:
            self.before_return(target)
        return target


__all__ = [
    "REASON_CANCELLED",
    "REASON_NO_PICTURE",
    "REASON_TIMEOUT",
    "REASON_TOOL_FAILED",
    "REASON_TOOL_MISSING",
    "FakeImageProvider",
    "FakeTextProvider",
    "ImageProvider",
    "ImageProviderError",
    "TextProvider",
]


class TextProvider(Protocol):
    def generate(
        self, prompt: str, model: str, cancel: threading.Event, schema: dict[str, Any] | None = None
    ) -> str: ...


@dataclass
class FakeTextProvider:
    reply: str = '{"suggestions":[]}'
    calls: list[tuple[str, str]] = field(default_factory=list)

    def generate(
        self, prompt: str, model: str, cancel: threading.Event, schema: dict[str, Any] | None = None
    ) -> str:
        self.calls.append((prompt, model))
        return self.reply
