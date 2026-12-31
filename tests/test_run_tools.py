"""Operator scripts use the running app's boundaries and isolated fake providers in tests."""

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import local_client, make_app, open_session, pair_child

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(settings, fake_clock, authorize):
    with local_client(make_app(settings, fake_clock), client=("127.0.0.1", 50001)) as test_client:
        yield authorize(test_client)


def test_replay_uses_recognition_pipeline_and_refuses_other_sessions_devices_and_pauses(client):
    cid, sid = open_session(client, players=("Child A",))
    token = pair_child(client.app, client, "p1")
    url = f"/api/sessions/{sid}/transcript/replay"
    body = {"campaign_id": cid, "text": "A vimbrel nods."}
    assert client.post(url, json=body, headers={"X-Dnd-Token": token}).status_code == 403
    remote = local_client(client.app, client=("192.168.1.62", 52011))
    assert remote.post(url, json=body, headers=client.headers).status_code == 403
    assert client.post(url, json={**body, "campaign_id": "other"}).status_code == 409
    audio = client.app.state.audio
    previous_key = audio.key
    try:
        audio.key = None
        assert client.post(url, json=body).status_code == 409
    finally:
        audio.key = previous_key
    client.put("/api/settings", json={"mic_paused": True}).raise_for_status()
    assert client.post(url, json=body).status_code == 409
    client.put("/api/settings", json={"mic_paused": False}).raise_for_status()
    assert client.post(url, json=body).json() == {"accepted": True}
    lines = client.get(f"/api/sessions/{sid}/transcript").json()["lines"]
    path = client.app.state.engine.paths.transcript_file(cid, sid)
    assert [json.loads(line) for line in path.read_text().splitlines()] == lines
    assert [row["text"] for row in lines] == ["A vimbrel nods."]
    assert "vimbrel" not in client.get("/api/child/view", headers={"X-Dnd-Token": token}).text


def test_replay_duration_spacing_and_original_session(client, monkeypatch):
    _, sid = open_session(client)
    replay = runpy.run_path(str(ROOT / "scripts/replay_transcript.py"))["replay"]
    now = [5.0]
    delays = []

    class Clock:
        @staticmethod
        def monotonic():
            return now[0]

        @staticmethod
        def sleep(delay):
            delays.append(delay)
            now[0] += delay

    monkeypatch.setitem(replay.__globals__, "time", Clock)
    replay(client, ["Glim", "Vem", "Pim"], 2)
    assert delays == [0, 60, 60]
    assert [r["text"] for r in client.get(f"/api/sessions/{sid}/transcript").json()["lines"]] == [
        "Glim",
        "Vem",
        "Pim",
    ]


@pytest.mark.parametrize("failure", [None, "picture", "summary"])
def test_smoke_reports_the_real_cycle_result_using_only_fakes(tmp_path, monkeypatch, failure):
    main = runpy.run_path(str(ROOT / "scripts/smoke_real.py"))["main"]
    settings = main.__globals__

    def forbidden():
        pytest.fail("a fake smoke run attempted to start a real provider")

    monkeypatch.setitem(settings, "ClaudeTextProvider", forbidden)
    monkeypatch.setitem(settings, "CodexImageProvider", forbidden)
    if failure == "picture":
        fake_image = settings["FakeImageProvider"]
        monkeypatch.setitem(settings, "FakeImageProvider", lambda: fake_image(behaviour="fail"))
    if failure == "summary":
        fake_text = settings["FakeTextProvider"]

        class FailedSummary(fake_text):
            def generate(self, prompt, model, cancel, schema=None):
                if schema is None:
                    raise RuntimeError("unavailable")
                return super().generate(prompt, model, cancel, schema)

        monkeypatch.setitem(settings, "FakeTextProvider", FailedSummary)
    data = tmp_path / "untouched"
    monkeypatch.setenv("DND_DATA_DIR", str(data))
    monkeypatch.setattr(sys, "argv", ["smoke_real.py", "--fake"])
    monkeypatch.setitem(settings, "EVIDENCE", tmp_path)
    status = main()
    report = (tmp_path / "smoke-fake.txt").read_text()
    assert not (tmp_path / "smoke-real.txt").exists()
    assert not data.exists()
    assert "suggestion: fake-text haiku," in report and "picture: fake," in report
    assert report.count("standing set: fake-text haiku,") == 1
    if failure:
        assert status == 1 and "FAIL:" in report
        assert ("Picture failed" if failure == "picture" else "Summary provider failed") in report
    else:
        assert status == 0 and report.splitlines()[-1] == "PASS"
        assert "summary: fake-text sonnet," in report


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("early_image", "Pending picture visible"),
        ("early_file", "Pending file accessible"),
        ("bad_image", "Approved JPEG missing"),
        ("revocation", "Child token still accepted"),
    ],
)
def test_smoke_detects_broken_child_boundaries(tmp_path, monkeypatch, fault, message):
    cycle = runpy.run_path(str(ROOT / "scripts/smoke_real.py"))["cycle"]
    client_type = cycle.__globals__["TestClient"]

    class BrokenClient(client_type):
        def request(self, method, url, **kwargs):
            response = super().request(method, url, **kwargs)
            if url == "/api/child/view":
                if fault == "early_image" and response.status_code == 200:
                    data = response.json()
                    data["main_image_url"] = "/unapproved"
                    return type(response)(200, json=data, request=response.request)
                if fault == "revocation" and response.status_code == 401:
                    return type(response)(200, json={}, request=response.request)
            if url.startswith("/api/files/"):
                if fault == "early_file" and response.status_code == 403:
                    return type(response)(200, content=b"pending", request=response.request)
                if fault == "bad_image" and response.status_code == 200:
                    return type(response)(200, content=b"wrong", request=response.request)
            return response

    monkeypatch.setitem(cycle.__globals__, "TestClient", BrokenClient)
    with pytest.raises(RuntimeError, match=message):
        cycle(tmp_path, True, [])


@pytest.mark.parametrize(
    ("minutes", "line"),
    [("nan", "Glim"), ("-1", "Vim"), ("0", "x" * 4097), ("0", "# sample")],
    ids=["nonfinite", "negative", "too-long", "empty"],
)
def test_replay_rejects_invalid_input_before_login(tmp_path, monkeypatch, minutes, line):
    script = ROOT / "scripts/replay_transcript.py"
    path = tmp_path / "sample.txt"
    path.write_text(line)
    monkeypatch.setattr(sys, "argv", [str(script), str(path), "--minutes", minutes])
    with pytest.raises(SystemExit) as error:
        runpy.run_path(str(script), run_name="__main__")
    assert error.value.code == 2


@pytest.mark.skipif(os.name != "nt", reason="PowerShell launcher targets Windows")
def test_launcher_builds_and_binds_all_interfaces_and_prints_home_address():
    path = ROOT / "scripts/launch.ps1"
    assert path.read_bytes().isascii()
    script = """
function Get-NetIPConfiguration {
    [pscustomobject]@{ IPv4DefaultGateway = 'gateway'; IPv4Address = @(@{IPAddress='192.168.1.25'});
        NetAdapter = @{Status='Up'}; NetIPv4Interface = @{InterfaceMetric=3} }
}
function npm.cmd { Write-Output "npm: $args"; $global:LASTEXITCODE=0 }
function uv { Write-Output "uv: $args LAN=$env:DND_LAN_IP"; $global:LASTEXITCODE=0 }
& ./scripts/launch.ps1
"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    output = result.stdout
    assert "npm: run build" in output
    assert "http://localhost:8420/parent" in output
    assert "http://192.168.1.25:8420/child" in output
    assert "uv: run python -m dnd.main --host 0.0.0.0 --port 8420 LAN=192.168.1.25" in output
