"""Stand-in command-line tools for the process and picture-adapter tests (never the real tool).

:func:`make_tool` writes a Python script and a launcher shaped like the npm shim the real
``codex`` is: on Windows a ``.cmd`` file that runs the interpreter with ``%*`` (so the tree is
``cmd.exe`` -> python launcher -> python, like ``codex.cmd`` -> node -> codex); elsewhere a
``/bin/sh`` script. :func:`pid_alive` and :func:`force_kill` let a test prove processes are gone
and clean up after a failing test.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def make_tool(folder: Path, name: str, body: str) -> str:
    """Write ``body`` (Python source) as ``<name>.py`` plus a launcher; return the launcher."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / f"{name}.py"
    source = textwrap.dedent(child_code_source()) + textwrap.dedent(body)
    script.write_text(source, encoding="utf-8")
    if sys.platform == "win32":
        shim = folder / f"{name}.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="ascii")
    else:
        shim = folder / name
        shim.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{script}' \"$@\"\n")
        shim.chmod(0o755)
    return str(shim)


def pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_uint32()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_dead(pids: list[int], timeout: float = 10.0) -> list[int]:
    """Wait until every pid has ended; returns those still alive after ``timeout``."""
    deadline = time.monotonic() + timeout
    alive = [p for p in pids if pid_alive(p)]
    while alive and time.monotonic() < deadline:
        time.sleep(0.05)
        alive = [p for p in alive if pid_alive(p)]
    return alive


def force_kill(pids: list[int]) -> None:
    """Teardown safety net: kill anything a failing test left running."""
    for pid in pids:
        if not pid_alive(pid):
            continue
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                check=False,
                creationflags=0x08000000,
            )
        else:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)


def read_pids(path: Path, count: int, timeout: float = 20.0) -> list[int]:
    """Wait until ``path`` holds ``count`` whitespace-separated pids; return them."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            parts = path.read_text(encoding="utf-8").split()
        except OSError:
            parts = []
        if len(parts) >= count:
            return [int(p) for p in parts[:count]]
        time.sleep(0.05)
    raise AssertionError(f"the tool did not record {count} pids in {path}")


def tree_tool_body(pid_file: Path, child_pid_file: Path) -> str:
    """A tool that starts a child process, records both pids, and then waits a long time.

    Pid files are written to a temporary name and renamed into place, so a reader never sees a
    half-written pid.
    """
    return f"""
        import os, pathlib, subprocess, sys, time
        child = subprocess.Popen([sys.executable, "-c", child_code({str(child_pid_file)!r})])
        _tmp = pathlib.Path({str(pid_file)!r} + ".tmp")
        _tmp.write_text(f"{{os.getpid()}} {{child.pid}}")
        os.replace(_tmp, {str(pid_file)!r})
        time.sleep(300)
    """


def child_code_source() -> str:
    """Source of ``child_code(path)``: Python code for a child that records its pid (atomically:
    a temporary name, then a rename) and waits."""
    return """
        def child_code(path):
            return (
                "import os, pathlib, time; "
                "pathlib.Path(" + repr(path + ".tmp") + ").write_text(str(os.getpid())); "
                "os.replace(" + repr(path + ".tmp") + ", " + repr(path) + "); "
                "time.sleep(300)"
            )
    """
