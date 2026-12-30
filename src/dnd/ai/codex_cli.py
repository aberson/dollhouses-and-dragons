"""The Codex picture adapter: ``codex exec`` (the Codex command-line tool's image tool).

Command (plan Step 6; flags confirmed in ``codex exec --help``, codex-cli 0.174.0)::

    codex.cmd exec --skip-git-repo-check --ephemeral --sandbox workspace-write -C <job dir> -

The prompt goes in on standard input (``-``), never in the argument list: on Windows ``codex`` is
an npm ``.cmd`` shim whose arguments pass through ``cmd.exe`` parsing. The job folder is fresh
and empty for every job, is also the process's working folder, and its path must hold only
plain characters (no ``% ! ^ & | < > "``), so nothing in the argument list can be read by
``cmd.exe`` as syntax. The run goes through :func:`dnd.ai.proc.run_tool`: 120 second timeout,
whole-process-tree kill on timeout or cancellation.

The executable is found with :func:`shutil.which` (``codex.cmd`` on Windows, ``codex``
elsewhere) at each job, so a tool installed after startup is picked up. A missing tool, a
non-zero exit, a timeout or no picture is an :class:`ImageProviderError`, never a crash.

**Which file is the picture.** Only a regular file inside the job folder is accepted (the name
the prompt asks for first, otherwise the newest file there with a picture signature); a path the
tool names in its output is never read from outside the job folder.

**The tool's own copy.** The image tool first writes each picture under
``%USERPROFILE%\\.codex\\generated_images\\<id>\\`` (``$CODEX_HOME/generated_images`` when
``CODEX_HOME`` is set) and then copies it into the job folder. After a job, the adapter deletes a
file there only when it can attribute it to this job: the path appears in this job's own output,
resolves inside ``generated_images``, is a regular file (not a link) and is byte-for-byte the
picture this job produced. It then removes that file's folder only if the folder is left empty.
When nothing can be attributed it deletes nothing there. The output is scanned for such paths in
linear time (:func:`find_generated_paths`), in the job's worker thread.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import shutil
import stat
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from dnd.ai.proc import ToolResult, ToolStartError, run_tool
from dnd.ai.prompts import OUTPUT_FILENAME
from dnd.ai.providers import (
    REASON_CANCELLED,
    REASON_NO_PICTURE,
    REASON_TIMEOUT,
    REASON_TOOL_FAILED,
    REASON_TOOL_MISSING,
    ImageProviderError,
)
from dnd.config import CODEX_IMAGE_TIMEOUT_S
from dnd.storage.images import read_picture_bytes, sniff_image_type

log = logging.getLogger(__name__)

# The resolver, kept as a module attribute so tests can make sure the real tool is never found.
_which = shutil.which

CODEX_EXE_NAMES: Final[tuple[str, ...]] = (
    ("codex.cmd", "codex.exe") if sys.platform == "win32" else ("codex",)
)
GENERATED_IMAGES_DIRNAME: Final = "generated_images"
# Characters a job-folder path may hold: nothing ``cmd.exe`` treats as syntax or expands.
_SAFE_PATH_RE: Final = re.compile(r"^[A-Za-z0-9 _.:\\/~()+,=@\-]+$")
_PICTURE_SUFFIXES: Final = (".png", ".jpg", ".jpeg", ".webp")
# Scanning the tool's output for paths of its own copies is a linear pass over whitespace-split
# tokens with plain string operations (no regular expression: a backtracking pattern over a long
# unbroken token, such as one line of base64, is quadratic). Longer tokens are skipped: a Windows
# path is at most a few hundred characters, doubled backslashes included.
MAX_PATH_TOKEN_CHARS: Final = 1024
# At most this many distinct candidate paths are checked per job (one picture per job).
MAX_GENERATED_PATHS: Final = 50
REFERENCE_FILENAME: Final = "reference.jpg"
# Characters that end a path inside a token (quotes, shell syntax, wildcards).
_PATH_STOP_CHARS: Final = frozenset("\"'<>|*?`")
_PATH_TRAILING_PUNCTUATION: Final = ".,;:)]}"
_STDOUT_TAIL_CHARS: Final = 400


def resolve_codex() -> str | None:
    """The Codex executable's full path from ``PATH`` (``None`` when it is not installed)."""
    for name in CODEX_EXE_NAMES:
        found = _which(name)
        if found:
            return found
    return None


def codex_home() -> Path:
    """``$CODEX_HOME`` or ``~/.codex``: where the tool keeps its state and picture copies."""
    raw = os.environ.get("CODEX_HOME")
    return Path(raw) if raw else Path.home() / ".codex"


def build_command(executable: str, job_dir: Path, *, reference: bool = False) -> list[str]:
    """The argument list for one picture job (the prompt goes on standard input)."""
    return [
        executable,
        "exec",
        "--skip-git-repo-check",
        "--ephemeral",
        "--sandbox",
        "workspace-write",
        "-C",
        str(job_dir),
        *(["-i", REFERENCE_FILENAME] if reference else []),
        "-",
    ]


def _is_inside(path: Path, folder: Path) -> bool:
    try:
        return path.resolve(strict=True).is_relative_to(folder.resolve(strict=True))
    except (OSError, RuntimeError):
        return False


def find_job_picture(job_dir: Path) -> Path | None:
    """The picture the tool wrote inside ``job_dir`` (never a path outside it), or ``None``."""
    expected = job_dir / OUTPUT_FILENAME
    # Resolving the file itself can fail while a Windows writer holds it. The direct child
    # of this job directory must be a regular file, never a reparse point.
    try:
        info = expected.lstat()
    except FileNotFoundError:
        pass
    else:
        reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        if stat.S_ISREG(info.st_mode) and not reparse:
            read_picture_bytes(expected, 16)
            return expected
    found: list[tuple[float, Path]] = []
    for root, dirs, files in os.walk(job_dir, followlinks=False):
        dirs[:] = [
            d for d in dirs if not ((Path(root) / d).is_symlink() or (Path(root) / d).is_junction())
        ]
        for name in files:
            path = Path(root) / name
            if path == job_dir / REFERENCE_FILENAME:
                continue
            if path.is_symlink() or not path.is_file() or not _is_inside(path, job_dir):
                continue
            if path.suffix.lower() not in _PICTURE_SUFFIXES:
                continue
            try:
                head = read_picture_bytes(path, 16)
                mtime = path.stat().st_mtime
            except PermissionError:
                raise
            except OSError:
                continue
            if sniff_image_type(head) is not None:
                found.append((mtime, path))
    if not found:
        return None
    return max(found, key=lambda item: item[0])[1]


def describe_job_dir(job_dir: Path, limit: int = 10) -> str:
    """What the job folder holds (names, sizes, whether readable), for the log and error text.

    Used when no picture is found, so a tool run that claims success but leaves nothing usable
    (for example a file this process may not read) can be diagnosed from the log.
    """
    parts: list[str] = []
    try:
        entries = sorted(job_dir.iterdir())
    except OSError as exc:
        return f"the job folder cannot be listed ({exc})"
    for entry in entries[:limit]:
        if entry.is_dir():
            parts.append(f"{entry.name} (folder)")
            continue
        try:
            size = entry.stat().st_size
            with entry.open("rb") as handle:
                handle.read(1)
            parts.append(f"{entry.name} ({size} bytes, readable)")
        except OSError as exc:
            parts.append(f"{entry.name} (not readable: {exc.strerror or exc})")
    if not parts:
        return "the job folder is empty"
    more = f" and {len(entries) - limit} more" if len(entries) > limit else ""
    return "the job folder holds " + "; ".join(parts) + more


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fold(text: str) -> str:
    """Compare form: one separator; case-insensitive on Windows (as its file system is)."""
    if sys.platform == "win32":
        return text.replace("/", "\\").lower()
    return text


def _root_prefixes(generated_root: Path) -> list[str]:
    """The spellings of ``generated_root`` a path in the output may start with (compare form)."""
    forms = {str(generated_root), str(generated_root.resolve())}
    home = Path.home()
    for form in list(forms):
        with contextlib.suppress(ValueError):
            forms.add(str(Path("~") / Path(form).relative_to(home)))
    return sorted({_fold(form.rstrip("\\/")) + _fold(os.sep) for form in forms})


def find_generated_paths(output: str, generated_root: Path) -> list[str]:
    """Paths in ``output`` under ``generated_root`` that name a picture (linear time).

    Each whitespace-separated token up to :data:`MAX_PATH_TOKEN_CHARS` long is checked with
    plain string operations: doubled backslashes (as the tool's log writes them) are collapsed,
    the token must hold one of the root's spellings, the path runs from there to the first quote
    or shell character, and it must end in a picture suffix.
    """
    prefixes = _root_prefixes(generated_root)
    found: list[str] = []
    seen: set[str] = set()
    for token in output.split():
        if len(found) >= MAX_GENERATED_PATHS:
            break
        if len(token) > MAX_PATH_TOKEN_CHARS or GENERATED_IMAGES_DIRNAME not in token.lower():
            continue
        text = token.replace("\\\\", "\\")
        folded = _fold(text)
        if len(folded) != len(text):  # pragma: no cover - a case fold that changed the length
            continue
        for prefix in prefixes:
            start = folded.find(prefix)
            if start < 0:
                continue
            end = start
            while end < len(text) and text[end] not in _PATH_STOP_CHARS:
                end += 1
            candidate = text[start:end].rstrip(_PATH_TRAILING_PUNCTUATION)
            if candidate.lower().endswith(_PICTURE_SUFFIXES) and candidate not in seen:
                seen.add(candidate)
                found.append(candidate)
            break
    return found


def remove_attributed_copies(output: str, picture_sha256: str, generated_root: Path) -> list[Path]:
    """Delete the tool's copies that this job's ``output`` names and that equal its picture.

    Returns the files removed. Anything not provably this job's picture is left alone. Called
    from the job's worker thread (inside :meth:`CodexImageProvider.generate`), never on the
    event loop.
    """
    if not generated_root.is_dir():
        return []
    removed: list[Path] = []
    for text in find_generated_paths(output, generated_root):
        candidate = Path(os.path.expanduser(text))
        try:
            if candidate.is_symlink() or not candidate.is_file():
                continue
            if not _is_inside(candidate, generated_root):
                continue
            resolved = candidate.resolve(strict=True)
            if resolved in removed or _sha256(resolved) != picture_sha256:
                continue
            resolved.unlink()
        except OSError as exc:
            log.warning("could not remove the tool's picture copy %s: %s", candidate, exc)
            continue
        removed.append(resolved)
        parent = resolved.parent
        if parent != generated_root.resolve():
            with contextlib.suppress(OSError):
                parent.rmdir()  # only when empty
    return removed


@dataclass
class CodexImageProvider:
    """The real picture provider (see the module docstring)."""

    timeout_s: float = CODEX_IMAGE_TIMEOUT_S
    # A fixed executable instead of searching PATH (tests point it at a stand-in script).
    executable: str | None = None
    name: str = "codex"
    # The last run, for the saved evidence and for logs.
    last_result: ToolResult | None = None
    last_command: list[str] | None = None
    last_removed_copies: list[Path] | None = None

    def generate(self, prompt: str, job_dir: Path, cancel: threading.Event) -> Path:
        executable = self.executable or resolve_codex()
        if executable is None:
            raise ImageProviderError(REASON_TOOL_MISSING, "the codex tool is not found on PATH")
        folder = job_dir.resolve()
        if not _SAFE_PATH_RE.fullmatch(str(folder)) or not _SAFE_PATH_RE.fullmatch(executable):
            raise ImageProviderError(
                REASON_TOOL_FAILED, "the job folder or tool path has characters cmd.exe would read"
            )
        command = build_command(
            executable, folder, reference=(folder / REFERENCE_FILENAME).is_file()
        )
        self.last_command = command
        self.last_removed_copies = None
        try:
            result = run_tool(command, prompt, timeout_s=self.timeout_s, cwd=folder, cancel=cancel)
        except ToolStartError as exc:
            raise ImageProviderError(REASON_TOOL_MISSING, str(exc)) from exc
        self.last_result = result
        if result.cancelled:
            raise ImageProviderError(REASON_CANCELLED, "the picture job was cancelled")
        if result.timed_out:
            raise ImageProviderError(
                REASON_TIMEOUT, f"the picture tool took longer than {self.timeout_s:g} seconds"
            )
        if result.returncode != 0:
            tail = result.stderr.strip()[-_STDOUT_TAIL_CHARS:]
            log.warning("codex exec exited with %s: %s", result.returncode, tail)
            raise ImageProviderError(
                REASON_TOOL_FAILED, f"the picture tool exited with status {result.returncode}"
            )
        try:
            picture = find_job_picture(folder)
        except PermissionError as exc:
            raise ImageProviderError(
                REASON_NO_PICTURE, f"{exc}; {describe_job_dir(folder)}"
            ) from exc
        if picture is None:
            contents = describe_job_dir(folder)
            log.warning("codex exec made no usable picture: %s", contents)
            raise ImageProviderError(
                REASON_NO_PICTURE, f"the picture tool made no usable picture ({contents})"
            )
        try:
            self.last_removed_copies = remove_attributed_copies(
                result.stdout + "\n" + result.stderr,
                _sha256(picture),
                codex_home() / GENERATED_IMAGES_DIRNAME,
            )
        except OSError as exc:  # pragma: no cover - cleanup never fails the job
            log.warning("could not tidy the tool's picture copies: %s", exc)
        return picture


__all__ = [
    "CODEX_EXE_NAMES",
    "GENERATED_IMAGES_DIRNAME",
    "CodexImageProvider",
    "build_command",
    "codex_home",
    "describe_job_dir",
    "find_generated_paths",
    "find_job_picture",
    "remove_attributed_copies",
    "resolve_codex",
]
