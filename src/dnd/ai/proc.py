"""Run a command-line tool with the prompt on standard input, a timeout and a whole-tree kill.

The AI command-line tools are agents, so they are boxed in (plan section 8). This module is the
one place that starts them:

* The argument list is passed to the operating system as a list, never through a shell. The
  prompt (room speech, typed names, scene text) goes in on **standard input** only, as UTF-8
  bytes, so characters such as ``& | % ^ " < >`` and newlines reach the tool unchanged. (On
  Windows ``codex`` is a ``.cmd`` shim, and the arguments of a ``.cmd`` pass through ``cmd.exe``
  parsing; standard input does not.)
* On Windows the tool is started suspended, put into a fresh **job object** with
  ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``, and only then resumed, so every process it starts (the
  shim's ``node``, and the real program ``node`` starts) is inside the job from its first
  instruction. A timeout or a cancellation terminates the whole job; closing the job handle when
  the run ends kills anything the tool left behind; and if this server process dies, Windows
  closes the handle and kills the tree too. ``taskkill /T /F`` is the fallback when the job
  cannot be made. Elsewhere the tool gets its own process group, which is killed as a whole.
* The run is blocking: call :func:`run_tool` from a worker thread. ``cancel`` (a
  :class:`threading.Event`) lets another thread stop it early, for example at server shutdown.

Output is captured up to a cap: past it, the first and the last half of the cap are kept (the
end of a tool's log usually says what it did last) and the middle is read and dropped, so the
tool never blocks on a full pipe.
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Final

log = logging.getLogger(__name__)

DEFAULT_MAX_OUTPUT_BYTES: Final = 1_000_000
_POLL_S: Final = 0.05
_READER_JOIN_S: Final = 5.0
_KILL_WAIT_S: Final = 10.0

# Windows process-creation flags and access rights.
_CREATE_SUSPENDED: Final = 0x00000004
_CREATE_NEW_PROCESS_GROUP: Final = 0x00000200
_CREATE_NO_WINDOW: Final = 0x08000000
_PROCESS_TERMINATE: Final = 0x0001
_PROCESS_SET_QUOTA: Final = 0x0100
_PROCESS_SUSPEND_RESUME: Final = 0x0800
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION: Final = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: Final = 0x00002000


class ToolStartError(Exception):
    """The tool could not be started (missing file, bad argument list)."""


@dataclass(frozen=True)
class ToolResult:
    """How a run ended. ``returncode`` is ``None`` when the tool was killed."""

    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    cancelled: bool
    seconds: float

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.cancelled


# --- Windows job objects -------------------------------------------------------------------------


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _kernel32() -> Any:
    """A private kernel32 handle with typed prototypes (never the shared ``ctypes.windll``)."""
    if sys.platform != "win32":  # pragma: no cover - Windows only
        raise OSError("job objects exist only on Windows")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = ctypes.c_void_p
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    k32.CreateJobObjectW.restype = handle
    k32.SetInformationJobObject.argtypes = [handle, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k32.SetInformationJobObject.restype = ctypes.c_int
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.OpenProcess.restype = handle
    k32.AssignProcessToJobObject.argtypes = [handle, handle]
    k32.AssignProcessToJobObject.restype = ctypes.c_int
    k32.TerminateJobObject.argtypes = [handle, ctypes.c_uint32]
    k32.TerminateJobObject.restype = ctypes.c_int
    k32.TerminateProcess.argtypes = [handle, ctypes.c_uint32]
    k32.TerminateProcess.restype = ctypes.c_int
    k32.CloseHandle.argtypes = [handle]
    k32.CloseHandle.restype = ctypes.c_int
    return k32


def _ntdll() -> Any:
    if sys.platform != "win32":  # pragma: no cover - Windows only
        raise OSError("ntdll exists only on Windows")
    nt = ctypes.WinDLL("ntdll")
    nt.NtResumeProcess.argtypes = [ctypes.c_void_p]
    nt.NtResumeProcess.restype = ctypes.c_long
    return nt


class _WinJob:
    """A kill-on-close job object holding one started-suspended process and its descendants."""

    def __init__(self) -> None:
        self._k32 = _kernel32()
        job = self._k32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        self._job: int | None = job
        info = _ExtendedLimitInformation()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = self._k32.SetInformationJobObject(
            job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)
        )
        if not ok:
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)

    def adopt_and_resume(self, pid: int) -> None:
        """Put the suspended process ``pid`` into the job, then let it run."""
        rights = _PROCESS_TERMINATE | _PROCESS_SET_QUOTA | _PROCESS_SUSPEND_RESUME
        process = self._k32.OpenProcess(rights, 0, pid)
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not self._k32.AssignProcessToJobObject(self._job, process):
                error = ctypes.get_last_error()
                self._k32.TerminateProcess(process, 1)
                raise ctypes.WinError(error)
            status = _ntdll().NtResumeProcess(process)
            if status != 0:
                self._k32.TerminateProcess(process, 1)
                raise OSError(f"could not resume the tool process (NTSTATUS {status:#x})")
        finally:
            self._k32.CloseHandle(process)

    def terminate(self) -> None:
        if self._job is not None:
            self._k32.TerminateJobObject(self._job, 1)

    def close(self) -> None:
        """Close the job handle; with kill-on-close this ends every process still in it."""
        if self._job is not None:
            self._k32.CloseHandle(self._job)
            self._job = None


# --- starting and stopping -----------------------------------------------------------------------


def _check_argv(argv: Sequence[str]) -> list[str]:
    if isinstance(argv, str) or not argv:
        raise ToolStartError("the command must be a non-empty list of arguments")
    out: list[str] = []
    for arg in argv:
        if not isinstance(arg, str) or "\x00" in arg:
            raise ToolStartError("every argument must be text without NUL characters")
        out.append(arg)
    return out


def _start(
    argv: list[str], cwd: Path | None, env: Mapping[str, str] | None
) -> tuple[subprocess.Popen[bytes], _WinJob | None]:
    common: dict[str, Any] = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "cwd": str(cwd) if cwd is not None else None,
        "env": dict(env) if env is not None else None,
        "shell": False,
    }
    if sys.platform != "win32":
        try:
            return subprocess.Popen(argv, start_new_session=True, **common), None
        except OSError as exc:
            raise ToolStartError(f"could not start {argv[0]}: {exc}") from exc
    try:
        job: _WinJob | None = _WinJob()
    except OSError as exc:  # pragma: no cover - a host that refuses job objects
        log.warning("could not make a job object (%s); falling back to taskkill /T", exc)
        job = None
    flags = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
    if job is not None:
        flags |= _CREATE_SUSPENDED
    try:
        proc = subprocess.Popen(argv, creationflags=flags, **common)
    except OSError as exc:
        if job is not None:
            job.close()
        raise ToolStartError(f"could not start {argv[0]}: {exc}") from exc
    if job is not None:
        try:
            job.adopt_and_resume(proc.pid)
        except OSError as exc:
            job.close()
            with contextlib.suppress(OSError):
                proc.kill()
            proc.wait(_KILL_WAIT_S)
            _close_pipes(proc)
            raise ToolStartError(f"could not box in {argv[0]}: {exc}") from exc
    return proc, job


def kill_tree(proc: subprocess.Popen[bytes], job: _WinJob | None = None) -> None:
    """Kill ``proc`` and every process it started; waits for ``proc`` itself to end."""
    if job is not None:
        job.terminate()
    elif sys.platform == "win32":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
                timeout=_KILL_WAIT_S,
                check=False,
            )
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
    if proc.poll() is None:
        with contextlib.suppress(OSError):
            proc.kill()
    try:
        proc.wait(_KILL_WAIT_S)
    except subprocess.TimeoutExpired:  # pragma: no cover - the OS did not kill it
        log.error("tool process %d did not end after a kill", proc.pid)


def _close_pipes(proc: subprocess.Popen[bytes]) -> None:
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None:
            with contextlib.suppress(OSError):
                pipe.close()


def _writer(pipe: IO[bytes], data: bytes) -> None:
    try:
        pipe.write(data)
        pipe.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass  # the tool stopped reading or was killed
    finally:
        with contextlib.suppress(OSError, ValueError):
            pipe.close()


CUT_MARKER: Final = b"\n[... output cut ...]\n"


class _CappedOutput:
    """Keeps all output up to ``cap`` bytes; past it, the first and last ``cap // 2`` bytes."""

    def __init__(self, cap: int) -> None:
        self.cap = max(cap, 2)
        self.head = bytearray()
        self.tail = bytearray()
        self.cut = False

    def add(self, chunk: bytes) -> None:
        if not self.cut:
            self.head.extend(chunk)
            if len(self.head) <= self.cap:
                return
            self.cut = True
            half = self.cap // 2
            self.tail = self.head[-(self.cap - half) :]
            del self.head[half:]
            return
        self.tail.extend(chunk)
        keep = self.cap - self.cap // 2
        if len(self.tail) > keep:
            del self.tail[: len(self.tail) - keep]

    def text(self) -> str:
        data = bytes(self.head) + (CUT_MARKER + bytes(self.tail) if self.cut else b"")
        return data.decode("utf-8", errors="replace")


def _reader(pipe: IO[bytes], sink: _CappedOutput) -> None:
    try:
        while True:
            chunk = pipe.read1(65536) if hasattr(pipe, "read1") else pipe.read(65536)
            if not chunk:
                return
            sink.add(chunk)
    except (OSError, ValueError):
        return


def run_tool(
    argv: Sequence[str],
    stdin_text: str,
    *,
    timeout_s: float,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    cancel: threading.Event | None = None,
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
) -> ToolResult:
    """Run ``argv`` (no shell) with ``stdin_text`` on standard input; blocking.

    Ends when the tool exits, when ``timeout_s`` passes (``timed_out``) or when ``cancel`` is set
    (``cancelled``); in the last two cases the whole process tree is killed first. Raises
    :class:`ToolStartError` when the tool cannot be started.
    """
    args = _check_argv(argv)
    if timeout_s <= 0:
        raise ValueError("timeout_s must be positive")
    data = stdin_text.encode("utf-8")
    started = time.monotonic()
    deadline = started + timeout_s
    proc, job = _start(args, cwd, env)
    out = _CappedOutput(max_output_bytes)
    err = _CappedOutput(max_output_bytes)
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    threads = [
        threading.Thread(target=_writer, args=(proc.stdin, data), daemon=True),
        threading.Thread(target=_reader, args=(proc.stdout, out), daemon=True),
        threading.Thread(target=_reader, args=(proc.stderr, err), daemon=True),
    ]
    for thread in threads:
        thread.start()
    timed_out = cancelled = False
    try:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                cancelled = True
                break
            if time.monotonic() >= deadline:
                timed_out = True
                break
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(_POLL_S)
        if timed_out or cancelled:
            kill_tree(proc, job)
    except BaseException:
        kill_tree(proc, job)
        raise
    finally:
        if job is not None:
            # Kill-on-close: anything the tool left running in the background ends here.
            job.close()
        for thread in threads:
            thread.join(_READER_JOIN_S)
        _close_pipes(proc)
    return ToolResult(
        returncode=None if (timed_out or cancelled) else proc.returncode,
        stdout=out.text(),
        stderr=err.text(),
        timed_out=timed_out,
        cancelled=cancelled,
        seconds=time.monotonic() - started,
    )


__all__ = ["DEFAULT_MAX_OUTPUT_BYTES", "ToolResult", "ToolStartError", "kill_tree", "run_tool"]
