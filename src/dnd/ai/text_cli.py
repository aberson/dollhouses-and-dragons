"""Run a signed-in text CLI in a fresh empty directory, with the prompt on stdin."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from dnd.ai.proc import run_tool
from dnd.config import TEXT_MODEL_CHOICES

log = logging.getLogger(__name__)


def _cleanup_job(parent: Path, job: Path) -> None:
    for attempt in range(3):
        try:
            if job.resolve().parent == parent:
                shutil.rmtree(job)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            if attempt == 2:
                log.warning("Could not remove text job folder %s: %s", job, exc)
            else:
                time.sleep(0.1)


class TextCli(ABC):
    provider: str

    @abstractmethod
    def command(self, folder: Path, model: str, schema: dict[str, Any] | None) -> list[str]: ...

    def environment(self) -> dict[str, str]:
        return dict(os.environ)

    def parse(self, output: str) -> str:
        return output.strip()

    def generate(
        self, prompt: str, model: str, cancel: threading.Event, schema: dict[str, Any] | None = None
    ) -> str:
        if not any(
            item["provider"] == self.provider and item["model"] == model
            for item in TEXT_MODEL_CHOICES
        ):
            raise ValueError("Unknown text model")
        parent = Path(tempfile.gettempdir()).resolve()
        job = parent / f"dnd-text-{uuid.uuid4().hex}"
        job.mkdir()
        try:
            folder = job / "run"
            folder.mkdir()
            result = run_tool(
                self.command(folder, model, schema),
                prompt,
                cwd=folder,
                timeout_s=60,
                env=self.environment(),
                cancel=cancel,
            )
            if not result.ok:
                reason = "timed out" if result.timed_out else "failed or cancelled"
                raise RuntimeError(f"{self.provider} text call {reason}")
            return self.parse(result.stdout)
        finally:
            _cleanup_job(parent, job)
