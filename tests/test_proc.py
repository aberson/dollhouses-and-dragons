"""``ai/proc.py`` with real processes: prompt on standard input, timeout, whole-tree kill.

The tool here is a stand-in shaped like the real one (on Windows a ``.cmd`` shim that starts the
Python launcher, which starts Python, which starts a child), never the real picture tool.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

import dnd.ai.proc as proc
from dnd.ai.proc import ToolStartError, run_tool
from fake_tools import force_kill, make_tool, pid_alive, read_pids, tree_tool_body, wait_dead

# Every character cmd.exe or a shell would treat as syntax, plus newlines and non-ASCII text.
NASTY = (
    "a & b | c % d ^ e \" f < g > h\nline two %PATH% !USERNAME! `x` $(y) 'z'\r\nCaf\u00e9 \u2728\n"
)


# The timeout case needs a real timeout; generous so the tree is up long before it fires.
TIMEOUT_TEST_S = 15.0


@pytest.fixture
def spawned() -> Iterator[list[int]]:
    """Pids a test started; anything still alive afterwards is killed (safety net only)."""
    pids: list[int] = []
    yield pids
    force_kill(pids)


def _tree(tmp_path: Path) -> tuple[str, Path, Path]:
    pid_file = tmp_path / "pids.txt"
    child_pid_file = tmp_path / "child_pid.txt"
    tool = make_tool(tmp_path / "tools", "tree", tree_tool_body(pid_file, child_pid_file))
    return tool, pid_file, child_pid_file


def _all_pids(pid_file: Path, child_pid_file: Path) -> list[int]:
    return read_pids(pid_file, 2) + read_pids(child_pid_file, 1)


# --- C1: timeout and cancellation kill the whole tree ---------------------------------------------


def test_c1_a_timed_out_tool_and_its_child_process_are_both_gone(
    tmp_path: Path, spawned: list[int]
) -> None:
    tool, pid_file, child_pid_file = _tree(tmp_path)
    result_box: dict[str, proc.ToolResult] = {}

    def run() -> None:
        # Generous: the three-level tree must be up (pids recorded, all alive) well before the
        # clock runs out, even on a loaded machine.
        result_box["r"] = run_tool([tool], "", timeout_s=TIMEOUT_TEST_S)

    runner = threading.Thread(target=run)
    runner.start()
    pids = _all_pids(pid_file, child_pid_file)
    spawned.extend(pids)
    # Both the tool and the child it started are running before the timeout.
    assert all(pid_alive(p) for p in pids), pids
    runner.join(60)
    assert not runner.is_alive()
    result = result_box["r"]
    assert result.timed_out and not result.cancelled
    assert result.returncode is None and not result.ok
    assert wait_dead(pids) == [], "a process of the tree survived the timeout"


def test_c1_cancelling_from_another_thread_kills_the_whole_tree(
    tmp_path: Path, spawned: list[int]
) -> None:
    tool, pid_file, child_pid_file = _tree(tmp_path)
    cancel = threading.Event()
    result_box: dict[str, proc.ToolResult] = {}
    runner = threading.Thread(
        target=lambda: result_box.update(r=run_tool([tool], "", timeout_s=120, cancel=cancel))
    )
    runner.start()
    pids = _all_pids(pid_file, child_pid_file)
    spawned.extend(pids)
    cancel.set()
    runner.join(30)
    assert not runner.is_alive()
    assert result_box["r"].cancelled and not result_box["r"].timed_out
    assert result_box["r"].seconds < 30
    assert wait_dead(pids) == []


@pytest.mark.skipif(sys.platform != "win32", reason="job objects are Windows only")
def test_c1_without_a_job_object_taskkill_still_kills_the_tree(
    tmp_path: Path, spawned: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse() -> None:
        raise OSError("no job objects here")

    monkeypatch.setattr(proc, "_WinJob", refuse)
    tool, pid_file, child_pid_file = _tree(tmp_path)
    cancel = threading.Event()
    # A long timeout and a cancel once the pids are known, so a slow start cannot race the kill.
    runner = threading.Thread(target=lambda: run_tool([tool], "", timeout_s=120, cancel=cancel))
    runner.start()
    pids = _all_pids(pid_file, child_pid_file)
    spawned.extend(pids)
    assert all(pid_alive(p) for p in pids), pids
    cancel.set()
    runner.join(60)
    assert not runner.is_alive()
    assert wait_dead(pids) == []


@pytest.mark.skipif(sys.platform != "win32", reason="job objects are Windows only")
def test_c1_a_child_left_running_after_a_normal_exit_is_killed(
    tmp_path: Path, spawned: list[int]
) -> None:
    child_pid_file = tmp_path / "child_pid.txt"
    body = f"""
        import subprocess, sys
        subprocess.Popen([sys.executable, "-c", child_code({str(child_pid_file)!r})],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        import pathlib, time
        while not pathlib.Path({str(child_pid_file)!r}).exists():
            time.sleep(0.05)
        print("done")
    """
    tool = make_tool(tmp_path / "tools", "leaver", body)
    result = run_tool([tool], "", timeout_s=60)
    assert result.ok, result
    child = read_pids(child_pid_file, 1)
    spawned.extend(child)
    assert wait_dead(child) == [], "the tool's leftover child survived the run"


# --- C2: the prompt reaches standard input unchanged; no shell -----------------------------------


def _echo_tool(tmp_path: Path) -> tuple[str, Path, Path]:
    received = tmp_path / "stdin.bin"
    argv_file = tmp_path / "argv.txt"
    body = f"""
        import json, pathlib, sys
        pathlib.Path({str(received)!r}).write_bytes(sys.stdin.buffer.read())
        pathlib.Path({str(argv_file)!r}).write_text(json.dumps(sys.argv[1:]))
    """
    return make_tool(tmp_path / "tools", "echo", body), received, argv_file


def test_c2_shell_characters_and_newlines_reach_stdin_unchanged(tmp_path: Path) -> None:
    tool, received, argv_file = _echo_tool(tmp_path)
    result = run_tool([tool, "exec", "-"], NASTY, timeout_s=60)
    assert result.ok, result
    assert received.read_bytes() == NASTY.encode("utf-8")
    # The prompt never appears among the arguments.
    assert argv_file.read_text(encoding="utf-8") == '["exec", "-"]'


def test_c2_a_large_prompt_is_written_whole(tmp_path: Path) -> None:
    tool, received, _ = _echo_tool(tmp_path)
    big = (NASTY * 5000)[:200_000]
    assert run_tool([tool], big, timeout_s=60).ok
    assert received.read_bytes() == big.encode("utf-8")


def test_c2_the_command_must_be_a_list_never_a_shell_string(tmp_path: Path) -> None:
    with pytest.raises(ToolStartError):
        run_tool("echo hello & whoami", "", timeout_s=5)  # type: ignore[arg-type]
    with pytest.raises(ToolStartError):
        run_tool([], "", timeout_s=5)
    with pytest.raises(ToolStartError):
        run_tool(["tool\x00evil"], "", timeout_s=5)


def test_c2_popen_is_never_given_a_shell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, object]] = []
    real = proc.subprocess.Popen

    def spy(*args: object, **kwargs: object) -> object:
        seen.append(kwargs)
        return real(*args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(proc.subprocess, "Popen", spy)
    tool, _, _ = _echo_tool(tmp_path)
    assert run_tool([tool], "x", timeout_s=60).ok
    assert seen and all(k.get("shell") is False for k in seen)


# --- results -------------------------------------------------------------------------------------


def test_exit_status_and_output_are_reported(tmp_path: Path) -> None:
    body = """
        import sys
        print("out text")
        print("err text", file=sys.stderr)
        sys.exit(3)
    """
    tool = make_tool(tmp_path / "tools", "fails", body)
    result = run_tool([tool], "", timeout_s=60)
    assert result.returncode == 3 and not result.ok
    assert "out text" in result.stdout and "err text" in result.stderr


def test_output_is_capped_keeping_its_start_and_end(tmp_path: Path) -> None:
    body = "import sys\nsys.stdout.write('START' + 'x' * 500000 + 'END')\n"
    tool = make_tool(tmp_path / "tools", "chatty", body)
    result = run_tool([tool], "", timeout_s=60, max_output_bytes=1000)
    assert result.ok
    assert result.stdout.startswith("START") and result.stdout.endswith("END")
    assert len(result.stdout) == 1000 + len(proc.CUT_MARKER)
    short = run_tool([tool], "", timeout_s=60, max_output_bytes=600_000)
    assert len(short.stdout) == 500008 and proc.CUT_MARKER.decode() not in short.stdout


def test_a_missing_tool_cannot_start(tmp_path: Path) -> None:
    with pytest.raises(ToolStartError):
        run_tool([str(tmp_path / "no-such-tool.exe")], "", timeout_s=5)


def test_timeout_must_be_positive(tmp_path: Path) -> None:
    tool, _, _ = _echo_tool(tmp_path)
    with pytest.raises(ValueError):
        run_tool([tool], "", timeout_s=0)
