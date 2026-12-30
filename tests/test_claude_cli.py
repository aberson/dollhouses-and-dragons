"""Run both adapters against stand-in executables. User text goes over stdin."""

import json
import threading
from pathlib import Path

import pytest

from dnd.ai import claude_cli, codex_text
from dnd.ai.claude_cli import ClaudeTextProvider
from dnd.ai.codex_text import CodexTextProvider
from dnd.ai.proc import ToolResult
from dnd.ai.prompts import suggestion_prompt
from dnd.ai.text_cli import TextCli
from fake_tools import make_tool


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_stdin_and_command_contract(provider, tmp_path, monkeypatch):
    note = '& | % ^ "'
    prompt = suggestion_prompt({"status": "playing"}, {}, "", [{"ts": "now", "text": note}], 4)
    assert "now " + note in prompt
    tool = make_tool(
        tmp_path,
        "record",
        """
        import json, os, sys
        from pathlib import Path
        keys = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID")
        result = {"args": sys.argv[1:], "prompt": sys.stdin.read(), "folder": str(Path.cwd()),
                  "files": os.listdir(), "inherited": [k for k in keys if k in os.environ]}
        print(json.dumps(result))
    """,
    )
    adapter: TextCli
    if provider == "claude":
        adapter = ClaudeTextProvider()
        monkeypatch.setattr(claude_cli.shutil, "which", lambda _: tool)
        for name in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID"):
            monkeypatch.setenv(name, "outer")
        model = "haiku"
    else:
        adapter = CodexTextProvider()
        monkeypatch.setattr(codex_text, "resolve_codex", lambda: tool)
        model = "gpt-6-luna"
    result = json.loads(adapter.generate(prompt, model, threading.Event()))
    assert result["prompt"] == prompt
    folder = Path(result["folder"])
    assert result["files"] == []
    assert not folder.parent.exists()
    if provider == "claude":
        assert result["inherited"] == []
        assert result["args"] == [
            "-p",
            "--model",
            "haiku",
            "--tools",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--setting-sources",
            "project",
            "--output-format",
            "json",
        ]
    else:
        assert result["args"] == [
            "exec",
            "--skip-git-repo-check",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "-C",
            str(folder),
            "--model",
            "gpt-6-luna",
            "-",
        ]


@pytest.mark.parametrize(
    "adapter,model", [(ClaudeTextProvider(), "haiku"), (CodexTextProvider(), "gpt-6-luna")]
)
def test_schema_file_or_argument_and_timeout(adapter, model, monkeypatch):
    from dnd.ai import text_cli

    schema = {"type": "object"}
    monkeypatch.setattr(claude_cli.shutil, "which", lambda _: "stub")
    monkeypatch.setattr(codex_text, "resolve_codex", lambda: "stub")

    def run(argv, stdin_text, *, timeout_s, cwd, env, cancel):
        assert timeout_s == 60 and stdin_text == "example"
        if model == "haiku":
            assert json.loads(argv[argv.index("--json-schema") + 1]) == schema
        else:
            path = Path(argv[argv.index("--output-schema") + 1])
            assert path.parent == cwd.parent and json.loads(path.read_text()) == schema
        return ToolResult(None, "", "", True, False, 60)

    monkeypatch.setattr(text_cli, "run_tool", run)
    with pytest.raises(RuntimeError, match="timed out"):
        adapter.generate("example", model, threading.Event(), schema)


def test_claude_structured_and_plain_reply():
    adapter = ClaudeTextProvider()
    assert json.loads(adapter.parse('{"structured_output":{"suggestions":[]}}')) == {
        "suggestions": []
    }
    assert adapter.parse('{"result":"ordinary summary"}') == "ordinary summary"
    assert adapter.parse("plain response") == "plain response"
    with pytest.raises(RuntimeError):
        adapter.parse('{"is_error":true}')


@pytest.mark.parametrize("adapter", [ClaudeTextProvider(), CodexTextProvider()])
def test_rejects_unlisted_model_before_resolving_executable(adapter, monkeypatch):
    monkeypatch.setattr(adapter, "command", lambda *_: pytest.fail("unlisted model reached CLI"))
    with pytest.raises(ValueError, match="Unknown text model"):
        adapter.generate("example", "unlisted model", threading.Event())


def test_missing_tools_and_unsafe_shim_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda _: None)
    monkeypatch.setattr(codex_text, "resolve_codex", lambda: None)
    for adapter, model in [(ClaudeTextProvider(), "haiku"), (CodexTextProvider(), "gpt-6-luna")]:
        with pytest.raises(FileNotFoundError):
            adapter.command(tmp_path, model, None)
    monkeypatch.setattr(codex_text, "resolve_codex", lambda: "codex.cmd")
    with pytest.raises(ValueError, match="Unsafe path"):
        CodexTextProvider().command(tmp_path / "Odd & End", "gpt-6-luna", None)
    monkeypatch.setattr(codex_text, "resolve_codex", lambda: "Odd & End/codex.cmd")
    with pytest.raises(ValueError, match="Unsafe path"):
        CodexTextProvider().command(tmp_path, "gpt-6-luna", None)


@pytest.mark.parametrize("success", [False, True])
def test_locked_job_folder_preserves_reply_or_original_error(
    tmp_path, monkeypatch, caplog, success
):
    from dnd.ai import text_cli

    adapter = ClaudeTextProvider()
    monkeypatch.setattr(text_cli.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(adapter, "command", lambda *_: ["stub"])
    result = ToolResult(0 if success else 1, "a reply", "", False, False, 1)
    monkeypatch.setattr(text_cli, "run_tool", lambda *a, **kw: result)
    attempts = []

    def busy(path):
        attempts.append(path)
        raise PermissionError("busy")

    monkeypatch.setattr(text_cli.shutil, "rmtree", busy)
    if success:
        assert adapter.generate("example", "haiku", threading.Event()) == "a reply"
    else:
        with pytest.raises(RuntimeError, match="claude text call failed"):
            adapter.generate("example", "haiku", threading.Event())
    assert len(attempts) == 3
    assert len(set(attempts)) == 1
    assert attempts[0].parent == tmp_path and attempts[0].is_dir()
    assert "Could not remove text job folder" in caplog.text


def test_job_folder_removed_when_lock_clears(tmp_path, monkeypatch, caplog):
    from dnd.ai import text_cli

    job = tmp_path / "dnd-text-example"
    job.mkdir()
    rmtree = text_cli.shutil.rmtree
    attempts = []

    def busy_once(path):
        attempts.append(path)
        if len(attempts) == 1:
            raise PermissionError("busy")
        rmtree(path)

    monkeypatch.setattr(text_cli.shutil, "rmtree", busy_once)
    text_cli._cleanup_job(tmp_path, job)
    assert attempts == [job, job]
    assert not job.exists()
    assert "Could not remove text job folder" not in caplog.text
