"""The Codex picture adapter against stand-in tools (never the real one).

The stand-ins are shaped like the real ``codex.cmd`` shim; they record the arguments and standard
input they got, and write pictures (or not) where each test needs.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

import dnd.ai.codex_cli as codex_cli
from dnd.ai.codex_cli import (
    CodexImageProvider,
    build_command,
    describe_job_dir,
    find_generated_paths,
    find_job_picture,
    remove_attributed_copies,
    resolve_codex,
)
from dnd.ai.providers import ImageProviderError
from fake_tools import make_tool

NASTY_PROMPT = 'Draw a meadow & a kite | 100% "blue" ^ <sun> >\nSecond line %PATH%'


@pytest.fixture
def job_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "work" / "job-7-abc"
    folder.mkdir(parents=True)
    return folder


@pytest.fixture
def codex_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "codex-home"
    (home / "generated_images").mkdir(parents=True)
    monkeypatch.setenv("CODEX_HOME", str(home))
    return home


def _picture_tool(tmp_path: Path, *, extra: str = "") -> tuple[str, Path]:
    """A stand-in that records argv/stdin/cwd, copies a picture through a fake generated_images
    folder like the real tool, prints that path, and writes picture.png in the job folder."""
    record = tmp_path / "record.json"
    body = f"""
        import json, os, pathlib, sys
        from PIL import Image
        prompt = sys.stdin.buffer.read().decode("utf-8")
        args = sys.argv[1:]
        job = pathlib.Path(args[args.index("-C") + 1])
        pathlib.Path({str(record)!r}).write_text(json.dumps(
            {{"args": args, "prompt": prompt, "cwd": os.getcwd(), "listing": os.listdir(job)}}))
        gen = pathlib.Path(os.environ["CODEX_HOME"]) / "generated_images" / "ig_123"
        gen.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1536, 1024), (30, 160, 90)).save(gen / "ig_123.png", format="PNG")
        (job / "picture.png").write_bytes((gen / "ig_123.png").read_bytes())
        print("Generated image saved to " + str(gen / "ig_123.png") + ".")
        {extra}
    """
    return make_tool(tmp_path / "tools", "codex", body), record


def test_c3_the_command_is_exactly_the_planned_one(job_dir: Path) -> None:
    assert build_command("codex.cmd", job_dir) == [
        "codex.cmd",
        "exec",
        "--skip-git-repo-check",
        "--ephemeral",
        "--sandbox",
        "workspace-write",
        "-C",
        str(job_dir),
        "-",
    ]


def test_c3_the_executable_is_found_with_shutil_which(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def which(name: str) -> str | None:
        asked.append(name)
        return f"C:/tools/{name}" if name == codex_cli.CODEX_EXE_NAMES[0] else None

    monkeypatch.setattr(codex_cli, "_which", which)
    assert resolve_codex() == f"C:/tools/{codex_cli.CODEX_EXE_NAMES[0]}"
    expected_first = "codex.cmd" if sys.platform == "win32" else "codex"
    assert asked[0] == expected_first
    # The resolver is shutil.which itself (the autouse fixture only swaps it for tests).
    source = Path(codex_cli.__file__).read_text(encoding="utf-8")
    assert "\n_which = shutil.which\n" in source


def test_c3_a_full_run_through_a_stand_in_tool(
    tmp_path: Path, job_dir: Path, codex_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool, record = _picture_tool(tmp_path)
    monkeypatch.setattr(
        codex_cli, "_which", lambda name: tool if name.startswith("codex") else None
    )
    provider = CodexImageProvider()
    picture = provider.generate(NASTY_PROMPT, job_dir, threading.Event())
    assert picture == job_dir.resolve() / "picture.png"
    seen = json.loads(record.read_text(encoding="utf-8"))
    assert seen["args"] == [
        "exec",
        "--skip-git-repo-check",
        "--ephemeral",
        "--sandbox",
        "workspace-write",
        "-C",
        str(job_dir.resolve()),
        "-",
    ]
    # The prompt went in on stdin, unchanged, and never into the argument list.
    assert seen["prompt"] == NASTY_PROMPT
    assert Path(seen["cwd"]).resolve() == job_dir.resolve()
    assert seen["listing"] == []  # a fresh, empty folder
    # The tool's own copy was attributed to this job (named in its output, same bytes) and removed.
    assert not (codex_home / "generated_images" / "ig_123" / "ig_123.png").exists()
    assert not (codex_home / "generated_images" / "ig_123").exists()
    assert (codex_home / "generated_images").is_dir()
    assert provider.last_removed_copies is not None and len(provider.last_removed_copies) == 1


@pytest.mark.parametrize(
    ("body", "reason", "timeout_s"),
    [
        # The tools that finish on their own get a generous timeout, so a slow start on a
        # loaded machine cannot turn their reason into "timeout".
        ("import sys\nsys.exit(2)\n", "tool_failed", 60.0),
        ("import sys\nsys.stdin.read()\nprint('no picture made')\n", "no_picture", 60.0),
        ("import time\ntime.sleep(60)\n", "timeout", 2.0),
    ],
)
def test_c3_exit_status_no_picture_and_timeout_are_failed_jobs(
    tmp_path: Path, job_dir: Path, body: str, reason: str, timeout_s: float
) -> None:
    tool = make_tool(tmp_path / "tools", "codex", body)
    provider = CodexImageProvider(executable=tool, timeout_s=timeout_s)
    with pytest.raises(ImageProviderError) as info:
        provider.generate("a meadow", job_dir, threading.Event())
    assert info.value.reason == reason


def test_c3_a_missing_tool_is_a_failed_job(job_dir: Path) -> None:
    # The autouse fixture: the lookup finds nothing.
    with pytest.raises(ImageProviderError) as info:
        CodexImageProvider().generate("a meadow", job_dir, threading.Event())
    assert info.value.reason == "tool_missing"
    with pytest.raises(ImageProviderError) as info:
        CodexImageProvider(executable=str(job_dir / "gone.exe")).generate(
            "a meadow", job_dir, threading.Event()
        )
    assert info.value.reason == "tool_missing"


def test_c3_cancel_stops_the_tool(tmp_path: Path, job_dir: Path) -> None:
    tool = make_tool(tmp_path / "tools", "codex", "import time\ntime.sleep(60)\n")
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    with pytest.raises(ImageProviderError) as info:
        CodexImageProvider(executable=tool).generate("x", job_dir, cancel)
    assert info.value.reason == "cancelled"


def test_c3_a_job_folder_with_cmd_syntax_in_its_path_is_refused_before_running(
    tmp_path: Path,
) -> None:
    ran = tmp_path / "ran.txt"
    tool = make_tool(tmp_path / "tools", "codex", f"open({str(ran)!r}, 'w').close()\n")
    for name in ("job-1-%PATH%", "job-1-a&b", "job-1-!x!"):
        folder = tmp_path / "work" / name
        folder.mkdir(parents=True)
        with pytest.raises(ImageProviderError) as info:
            CodexImageProvider(executable=tool).generate("x", folder, threading.Event())
        assert info.value.reason == "tool_failed"
    assert not ran.exists()


# --- C4: only a file inside the job's own folder ------------------------------------------------


def test_c4_a_picture_named_in_the_output_outside_the_job_folder_is_never_read(
    tmp_path: Path, job_dir: Path
) -> None:
    outside = tmp_path / "secret.png"
    Image.new("RGB", (64, 64), (200, 0, 0)).save(outside, format="PNG")
    before = outside.read_bytes()
    body = f"print('Saved the picture to {outside.as_posix()}')\n"
    tool = make_tool(tmp_path / "tools", "codex", body)
    with pytest.raises(ImageProviderError) as info:
        CodexImageProvider(executable=tool).generate("x", job_dir, threading.Event())
    assert info.value.reason == "no_picture"
    assert outside.read_bytes() == before


def test_c4_find_job_picture_ignores_links_and_non_pictures(tmp_path: Path, job_dir: Path) -> None:
    (job_dir / "notes.png").write_text("not a picture")
    assert find_job_picture(job_dir) is None
    outside = tmp_path / "outside.png"
    Image.new("RGB", (8, 8)).save(outside, format="PNG")
    try:
        os.symlink(outside, job_dir / "picture.png")
    except OSError:
        pytest.skip("this account cannot make symbolic links")
    assert find_job_picture(job_dir) is None


def test_c4_another_name_in_the_job_folder_is_accepted(job_dir: Path) -> None:
    nested = job_dir / "out"
    nested.mkdir()
    Image.new("RGB", (8, 8)).save(nested / "meadow.png", format="PNG")
    assert find_job_picture(job_dir) == nested / "meadow.png"


# --- C16: the tool's own copy --------------------------------------------------------------------


def _png(path: Path, colour: tuple[int, int, int]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), colour).save(path, format="PNG")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_c16_an_unnamed_copy_is_left_alone(codex_home: Path) -> None:
    root = codex_home / "generated_images"
    digest = _png(root / "ig_1" / "a.png", (1, 2, 3))
    assert remove_attributed_copies("all done", digest, root) == []
    assert (root / "ig_1" / "a.png").exists()


def test_c16_a_named_copy_with_different_bytes_is_left_alone(codex_home: Path) -> None:
    root = codex_home / "generated_images"
    _png(root / "ig_1" / "a.png", (1, 2, 3))
    other = hashlib.sha256(b"another picture").hexdigest()
    output = f"saved {root / 'ig_1' / 'a.png'}"
    assert remove_attributed_copies(output, other, root) == []
    assert (root / "ig_1" / "a.png").exists()


def test_c16_a_named_file_outside_generated_images_is_left_alone(
    tmp_path: Path, codex_home: Path
) -> None:
    root = codex_home / "generated_images"
    elsewhere = tmp_path / "elsewhere" / "generated_images" / "b.png"
    digest = _png(elsewhere, (4, 5, 6))
    sneaky = root / ".." / ".." / "elsewhere" / "generated_images" / "b.png"
    output = f"saved {elsewhere}\nsaved {sneaky}"
    assert remove_attributed_copies(output, digest, root) == []
    assert elsewhere.exists()


def test_c16_only_the_attributed_copy_goes_and_a_shared_folder_stays(codex_home: Path) -> None:
    root = codex_home / "generated_images"
    digest = _png(root / "ig_1" / "mine.png", (7, 8, 9))
    _png(root / "ig_1" / "someone-else.png", (9, 9, 9))
    output = f"Image saved to `{root / 'ig_1' / 'mine.png'}`."
    removed = remove_attributed_copies(output, digest, root)
    assert [p.name for p in removed] == ["mine.png"]
    assert (root / "ig_1" / "someone-else.png").exists()
    assert (root / "ig_1").is_dir()


def test_c16_a_job_whose_output_names_nothing_deletes_nothing(
    tmp_path: Path, job_dir: Path, codex_home: Path
) -> None:
    unrelated = codex_home / "generated_images" / "ig_old" / "old.png"
    _png(unrelated, (11, 12, 13))
    body = """
        import pathlib, sys
        from PIL import Image
        args = sys.argv[1:]
        job = pathlib.Path(args[args.index("-C") + 1])
        Image.new("RGB", (32, 32), (11, 12, 13)).save(job / "picture.png", format="PNG")
    """
    tool = make_tool(tmp_path / "tools", "codex", body)
    provider = CodexImageProvider(executable=tool)
    provider.generate("x", job_dir, threading.Event())
    assert unrelated.exists()
    assert provider.last_removed_copies == []


def test_c16_the_real_tools_log_shape_is_attributed(codex_home: Path) -> None:
    # The copy step as codex-cli 0.174.0 logs it (PowerShell inside the sandbox; backslashes
    # doubled in the log), with this test's folders.
    root = codex_home / "generated_images"
    picture = root / "01a2c53d-d445-7aa3" / "exec-00ff0477.png"
    digest = _png(picture, (21, 22, 23))
    doubled = str(picture).replace("\\", "\\\\")
    log = (
        "exec\n"
        '"C:\\\\Windows\\\\System32\\\\WindowsPowerShell\\\\v1.0\\\\powershell.exe" -Command '
        f"'$source = '\"'{doubled}'\n"
        "Copy-Item -LiteralPath \"'$source -Destination .'\"\\\\picture.png"
        " -ErrorAction Stop\n succeeded in 213ms:\nTrue\n"
    )
    removed = remove_attributed_copies(log, digest, root)
    assert [p.name for p in removed] == ["exec-00ff0477.png"]
    assert not picture.parent.exists()


# --- C19: the output scan is linear and bounded ---------------------------------------------------

SCAN_LIMIT_S = 0.5
ONE_MB = 1_000_000


def _worst_case_outputs(root: Path) -> dict[str, str]:
    """Outputs that make a backtracking path pattern quadratic, each about 1 MB or more."""
    noise = base64.b64encode(os.urandom(750_000)).decode("ascii")  # one line, 1 MB
    return {
        "base64 line": noise,
        "100,000 slashes": "/a" * 100_000 + " " + "/" * 100_000,
        "no whitespace, root spelled out": (str(root) + "\\x") * (ONE_MB // (len(str(root)) + 3)),
        "drive prefixes": "C:/generated_images/" * (ONE_MB // 20),
        "many root tokens": (" " + str(root / "x" / ("a" * 900))) * (ONE_MB // 950),
    }


@pytest.mark.parametrize(
    "case",
    [
        "base64 line",
        "100,000 slashes",
        "no whitespace, root spelled out",
        "drive prefixes",
        "many root tokens",
    ],
)
def test_c19_a_worst_case_output_is_scanned_in_well_under_a_second(
    codex_home: Path, case: str
) -> None:
    root = codex_home / "generated_images"
    output = _worst_case_outputs(root)[case]
    assert len(output) >= 200_000
    digest = _png(root / "ig_1" / "keep.png", (31, 32, 33))
    started = time.perf_counter()
    removed = remove_attributed_copies(output, digest, root)
    elapsed = time.perf_counter() - started
    assert elapsed < SCAN_LIMIT_S, f"{case}: {elapsed:.2f} s"
    assert removed == []
    assert (root / "ig_1" / "keep.png").exists()


def test_c19_a_real_path_inside_a_megabyte_of_noise_is_still_found_by_content(
    codex_home: Path,
) -> None:
    root = codex_home / "generated_images"
    digest = _png(root / "ig_9" / "exec-1.png", (41, 42, 43))
    decoy_digest = _png(root / "ig_9" / "exec-2.png", (44, 45, 46))
    noise = base64.b64encode(os.urandom(750_000)).decode("ascii")
    output = (
        f"{noise}\nGenerated image saved to {root / 'ig_9' / 'exec-1.png'}.\n"
        f"also saw {root / 'ig_9' / 'exec-2.png'}\n{noise}"
    )
    started = time.perf_counter()
    removed = remove_attributed_copies(output, digest, root)
    assert time.perf_counter() - started < SCAN_LIMIT_S
    assert [p.name for p in removed] == ["exec-1.png"]
    # Named too, but its bytes differ from this job's picture: kept.
    assert (root / "ig_9" / "exec-2.png").exists()
    assert decoy_digest != digest


def test_c19_find_generated_paths_reads_only_paths_under_the_root(
    tmp_path: Path, codex_home: Path
) -> None:
    root = codex_home / "generated_images"
    inside = root / "ig_1" / "a.png"
    outside = tmp_path / "elsewhere" / "generated_images" / "b.png"
    too_long = root / "ig_1" / ("x" * 1100 + ".png")
    output = (
        f"saved '{inside}' and {outside} and {too_long} and {root / 'ig_1' / 'notes.txt'} "
        f"and ~/x/generated_images/c.png"
    )
    assert find_generated_paths(output, root) == [str(inside)]
    assert codex_cli.MAX_PATH_TOKEN_CHARS == 1024


def test_no_usable_picture_is_described_in_the_error(
    tmp_path: Path, job_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = """
        import pathlib, sys
        args = sys.argv[1:]
        job = pathlib.Path(args[args.index("-C") + 1])
        (job / "picture.png").write_bytes(b"\\x89PNG\\r\\n\\x1a\\n" + b"0" * 64)
        (job / "notes").mkdir()
    """
    tool = make_tool(tmp_path / "tools", "codex", body)
    real_open = Path.open

    def deny(self: Path, *args: object, **kwargs: object) -> object:
        if self.name == "picture.png":
            raise PermissionError(13, "Access is denied")
        return real_open(self, *args, **kwargs)  # type: ignore[call-overload]

    real_resolve = Path.resolve

    def deny_resolve(self: Path, strict: bool = False) -> Path:
        if strict and self.name == "picture.png":
            raise PermissionError(13, "Access is denied")
        return real_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "open", deny)
    monkeypatch.setattr(Path, "resolve", deny_resolve)
    monkeypatch.setattr("dnd.storage.images.time", type("Clock", (), {"sleep": lambda _s: None}))
    with pytest.raises(ImageProviderError) as info:
        CodexImageProvider(executable=tool).generate("x", job_dir, threading.Event())
    assert info.value.reason == "no_picture"
    assert "picture.png: denied after 5s" in str(info.value)
    assert "current account owns file=" in str(info.value)
    monkeypatch.undo()
    assert describe_job_dir(tmp_path / "missing").startswith("the job folder cannot be listed")


@pytest.mark.parametrize("permanent", [False, True])
def test_picture_read_retries_are_bounded(
    job_dir: Path, monkeypatch: pytest.MonkeyPatch, permanent: bool
) -> None:
    from dnd.ai.proc import ToolResult
    from dnd.storage import images

    path = job_dir / "picture.png"
    Image.new("RGB", (24, 24)).save(path)
    original = Path.open
    waits: list[float] = []
    monkeypatch.setattr(images, "time", type("Clock", (), {"sleep": waits.append}))
    monkeypatch.setattr(
        images, "_denied_details", lambda _path: "owner=fixture; read access denied"
    )
    monkeypatch.setattr(
        codex_cli, "run_tool", lambda *a, **kw: ToolResult(0, "", "", False, False, 0)
    )

    def flaky(self, *args, **kwargs):
        if self == path and (permanent or len(waits) < 2):
            raise PermissionError("busy")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky)
    provider = CodexImageProvider(executable="stand-in")
    if permanent:
        with pytest.raises(ImageProviderError, match=r"denied after 5s.*owner=fixture") as exc:
            provider.generate("portrait", job_dir, threading.Event())
        assert exc.value.reason == "no_picture"
        assert waits == [0.1, 0.2, 0.4, 0.8, 1.5, 2.0]
    else:
        assert provider.generate("portrait", job_dir, threading.Event()) == path
        assert waits == [0.1, 0.2]


@pytest.mark.parametrize("attached", [True, False])
def test_adapter_forwards_only_a_present_reference(job_dir, tmp_path, codex_home, attached):
    tool, record = _picture_tool(tmp_path)
    if attached:
        Image.new("RGB", (24, 24)).save(job_dir / "reference.jpg")
    provider = CodexImageProvider(executable=tool)
    provider.generate("portrait", job_dir, threading.Event())
    args = json.loads(record.read_text())["args"]
    assert args[args.index("-C") + 2 :] == (["-i", "reference.jpg", "-"] if attached else ["-"])
