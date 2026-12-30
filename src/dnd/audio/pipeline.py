"""One host microphone, scoped to the open session and the parent's pause switch."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections import deque
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from dnd.audio.capture import MicCapture
from dnd.audio.devices import device_index_from_env
from dnd.audio.stt import Transcript, WhisperTranscriber
from dnd.audio.vad import SileroVadPredictor, VadGate
from dnd.game.engine import Engine
from dnd.settings import settings_values
from dnd.ws.topics import Topic

log = logging.getLogger(__name__)
type Key = tuple[str, str]
type Segment = NDArray[np.int16]


class Capture(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    def __aiter__(self) -> AsyncIterator[Segment]: ...


class Recognizer(Protocol):
    async def transcribe(self, audio: Segment) -> Transcript: ...


def microphone(models: Path) -> Capture:
    model = models / "silero_vad.onnx"
    if not model.is_file():
        raise FileNotFoundError("Silero VAD model missing. Run scripts/fetch_models.py.")
    return MicCapture(
        vad=VadGate(predictor=SileroVadPredictor(model)), device_index=device_index_from_env()
    )


def whisper(models: Path) -> Recognizer:
    return WhisperTranscriber(cache_dir=models)


class AudioPipeline:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.capture_factory: Callable[[Path], Capture] = microphone
        self.recognizer_factory: Callable[[Path], Recognizer] = whisper
        self.models = engine.paths.data_dir / "models"
        self.disabled = os.environ.get("DND_DISABLE_AUDIO") == "1"
        self.key: Key | None = None
        self.paused = False
        self.status = "Not listening"
        self.recent: deque[dict[str, Any]] = deque(maxlen=100)
        self._capture: Capture | None = None
        self._worker: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    async def refresh(self) -> None:
        async with self._lock:
            key = await asyncio.to_thread(self.engine.current_session_snapshot)
            values, options = await asyncio.to_thread(settings_values, self.engine.paths, key)
            pause_changed = self.paused != values["mic_paused"]
            self.paused = values["mic_paused"]
            if key != self.key:
                await self._stop()
                self.recent.clear()
                self.key = key
            if not key or self.disabled or values["mic_paused"] or not options.get("whisper"):
                await self._stop()
                self.status = "Not listening"
                if pause_changed and key:
                    self.engine.publish(
                        *key,
                        Topic.notices,
                        {"level": "info", "source": "mic", "message": self.status},
                    )
                return
            if self._worker is None or self._worker.done():
                self.status = "Starting microphone"
                self._worker = asyncio.create_task(self._listen(key))

    async def _listen(self, key: Key) -> None:
        try:
            capture = self.capture_factory(self.models)
            recognizer = await asyncio.to_thread(self.recognizer_factory, self.models)
            await capture.start()
            self._capture = capture
            self.status = "Listening"
            self.engine.publish(
                *key, Topic.notices, {"level": "info", "source": "mic", "message": self.status}
            )
            async for segment in capture:
                line = await recognizer.transcribe(segment)
                if line.text.strip():
                    self.record_line(key, line.text, line.confidence)
            raise RuntimeError("Microphone stream ended")
        except Exception as exc:
            log.exception("microphone or transcription unavailable")
            reason = "Check microphone and models."
            if isinstance(exc, FileNotFoundError):
                reason = str(exc)
            self.status = f"Not listening. {reason}"
            self.engine.publish(
                *key, Topic.notices, {"level": "warn", "source": "mic", "message": self.status}
            )
        finally:
            if self._capture is not None:
                await self._capture.stop()
                self._capture = None

    def record_line(self, key: Key, text: str, confidence: float) -> None:
        """Record and publish one recognized or replayed line on the app's event loop."""
        payload = {"ts": self.engine.clock(), "text": text, "confidence": confidence}
        path = self.engine.paths.transcript_file(*key)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.recent.append(payload)
        self.engine.publish(*key, Topic.transcript, payload)

    async def _stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None

    async def close(self, key: Key | None = None) -> None:
        async with self._lock:
            if key is None or self.key == key:
                await self._stop()
                self.key = None
                self.status = "Not listening"
                self.recent.clear()
