"""The parent microphone from session creation through the protected HTTP and socket feeds."""

import asyncio
import json
import threading
from unittest.mock import Mock

import numpy as np
import pytest

from dnd.audio.stt import Transcript
from helpers import VALID_OPTIONS, append_event, local_client, make_app, open_session, pair_child
from test_ws import assert_nothing_pending, authed


class Capture:
    def __init__(self):
        self.frames = asyncio.Queue()
        self.started = threading.Event()
        self.stopped = threading.Event()

    async def start(self):
        self.started.set()

    async def stop(self):
        self.stopped.set()

    async def __aiter__(self):
        while True:
            yield await self.frames.get()


class Recognizer:
    def __init__(self):
        self.calls = []
        self.in_flight = threading.Event()

    async def transcribe(self, frame):
        value = frame.item()
        self.calls.append(value)
        if value == 9:
            self.in_flight.set()
            await asyncio.Event().wait()
        return Transcript(
            text="" if value == 0 else f"Utterance {value}",
            confidence=0.75,
            language="en",
            duration_ms=50,
        )


def test_repeated_refresh_keeps_one_live_listener(client, valid_options):
    audio = client.app.state.audio
    audio.disabled = False
    capture = Capture()
    factory = Mock(side_effect=[capture])
    audio.capture_factory = factory
    recognizer = Recognizer()
    audio.recognizer_factory = lambda _: recognizer
    cid, sid = open_session(client, options=valid_options)
    assert capture.started.wait(3)

    with authed(client, client.headers["X-Dnd-Token"], ["transcript"]) as ws:
        client.put("/api/settings", json={"mic_paused": False}).raise_for_status()
        repeat = client.post(
            f"/api/campaigns/{cid}/sessions", json={"name": "Session 1", "options": valid_options}
        )
        assert repeat.status_code == 409
        # Session creation refuses a repeated POST before reaching its refresh call.
        client.portal.call(audio.refresh)
        client.portal.call(capture.frames.put_nowait, np.array([4], dtype=np.int16))
        factory.assert_called_once()
        message = ws.receive_json()
        assert message["topic"] == "transcript"
        line = message["payload"]
        assert line == {"ts": line["ts"], "text": "Utterance 4", "confidence": 0.75}
        path = client.app.state.engine.paths.transcript_file(cid, sid)
        assert [json.loads(row) for row in path.read_text().splitlines()] == [line]
        assert recognizer.calls == [4]
        assert_nothing_pending(ws)


def test_segments_pause_resume_and_end(client, valid_options):
    audio = client.app.state.audio
    audio.disabled = False
    first, second = Capture(), Capture()
    captures = iter((first, second))
    recognizer = Recognizer()
    audio.capture_factory = lambda _: next(captures)
    audio.recognizer_factory = lambda _: recognizer
    cid, sid = open_session(client, options=valid_options)
    assert first.started.wait(3)
    client.portal.call(audio.close, (cid, "s-elsewhere"))
    assert not first.stopped.is_set()
    path = client.app.state.engine.paths.transcript_file(cid, sid)

    def inject(capture, n):
        client.portal.call(capture.frames.put_nowait, np.array([n], dtype=np.int16))

    with authed(client, client.headers["X-Dnd-Token"], ["transcript"]) as ws:
        inject(first, 0)
        inject(first, 1)
        message = ws.receive_json()
        assert message["topic"] == "transcript"
        line = message["payload"]
        assert line == {"ts": line["ts"], "text": "Utterance 1", "confidence": 0.75}
        assert json.loads(path.read_text()) == line
        inject(first, 9)
        assert recognizer.in_flight.wait(3)
        client.put("/api/settings", json={"mic_paused": True}).raise_for_status()
        assert first.stopped.is_set()
        inject(first, 2)
        assert_nothing_pending(ws)
        assert json.loads(path.read_text()) == line
        client.put("/api/settings", json={"mic_paused": False}).raise_for_status()
        assert second.started.wait(3)
        inject(second, 3)
        message = ws.receive_json()
        assert message["payload"]["text"] == "Utterance 3"
        assert recognizer.calls == [0, 1, 9, 3]
        lines = [json.loads(row) for row in path.read_text().splitlines()]
        assert lines == [line, message["payload"]]
        assert client.get(f"/api/sessions/{sid}/transcript").json() == {
            "mic_paused": False,
            "status": "Listening",
            "lines": lines,
        }
        append_event(client, cid, sid, "session_ended", {})
        assert second.stopped.is_set()
        assert not audio.recent


@pytest.mark.parametrize(("disabled", "whisper"), [(True, True), (False, False)])
def test_audio_off_never_opens_microphone(client, disabled, whisper):
    audio = client.app.state.audio
    assert audio.disabled is True
    audio.disabled = disabled
    audio.recognizer_factory = lambda _: Recognizer()
    opened = threading.Event()
    audio.capture_factory = lambda _: opened.set()
    _, sid = open_session(client, options={**VALID_OPTIONS, "whisper": whisper})
    assert client.get(f"/api/sessions/{sid}/transcript").json() == {
        "mic_paused": False,
        "status": "Not listening",
        "lines": [],
    }
    assert not opened.is_set()


def test_missing_model_warns_parent_without_stopping_session(client, valid_options, monkeypatch):
    from dnd.audio import pipeline

    def unexpected_capture(**kwargs):
        raise AssertionError("a missing model must be detected before opening the microphone")

    monkeypatch.setattr(pipeline, "MicCapture", unexpected_capture)
    client.app.state.audio.recognizer_factory = lambda _: Recognizer()
    client.app.state.audio.disabled = False
    with authed(client, client.headers["X-Dnd-Token"], ["notices"]) as ws:
        _, sid = open_session(client, options=valid_options)
        notice = ws.receive_json()["payload"]
        assert notice == {
            "level": "warn",
            "source": "mic",
            "message": "Not listening. Silero VAD model missing. Run scripts/fetch_models.py.",
        }
        assert client.get(f"/api/sessions/{sid}/transcript").json()["status"] == notice["message"]


def test_recovered_session_honors_persistent_pause(client, settings, authorize, valid_options):
    _, sid = open_session(client, options=valid_options, players=("Child A",))
    child = {"X-Dnd-Token": pair_child(client.app, client, "p1")}
    assert client.get(f"/api/sessions/{sid}/transcript", headers=child).status_code == 403
    assert client.put("/api/settings", json={"mic_paused": True}, headers=child).status_code == 403
    client.put("/api/settings", json={"mic_paused": True}).raise_for_status()
    app = make_app(settings)
    app.state.audio.disabled = False
    capture = Capture()
    app.state.audio.capture_factory = lambda _: capture
    app.state.audio.recognizer_factory = lambda _: Recognizer()
    with local_client(app) as recovered:
        authorize(recovered)
        assert recovered.get(f"/api/sessions/{sid}/transcript").json() == {
            "status": "Not listening",
            "mic_paused": True,
            "lines": [],
        }
        assert not capture.started.is_set()
        recovered.put("/api/settings", json={"mic_paused": False}).raise_for_status()
        assert capture.started.wait(3)
    assert capture.stopped.is_set()


def test_microphone_open_failure_warns_and_next_refresh_restarts_listening(client, valid_options):
    class Unavailable(Capture):
        async def start(self):
            raise OSError("no microphone")

    audio = client.app.state.audio
    audio.disabled = False
    recovered = Capture()
    attempts = iter((Unavailable(), recovered))
    audio.capture_factory = lambda _: next(attempts)
    audio.recognizer_factory = lambda _: Recognizer()
    with authed(client, client.headers["X-Dnd-Token"], ["notices"]) as ws:
        open_session(client, options=valid_options)
        assert ws.receive_json()["payload"] == {
            "level": "warn",
            "source": "mic",
            "message": "Not listening. Check microphone and models.",
        }
        client.put("/api/settings", json={"mic_paused": False}).raise_for_status()
        assert recovered.started.wait(3)
        assert ws.receive_json()["payload"] == {
            "level": "info",
            "source": "mic",
            "message": "Listening",
        }
