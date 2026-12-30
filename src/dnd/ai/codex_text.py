"""Codex text adapter. Only fixed options, allowed models and safe local paths enter argv."""

import json
from pathlib import Path
from typing import Any

from dnd.ai.codex_cli import _SAFE_PATH_RE, resolve_codex
from dnd.ai.text_cli import TextCli


class CodexTextProvider(TextCli):
    provider = "codex"

    def command(self, folder: Path, model: str, schema: dict[str, Any] | None) -> list[str]:
        executable = resolve_codex()
        if not executable:
            raise FileNotFoundError("Codex command-line tool missing")
        if not _SAFE_PATH_RE.fullmatch(str(folder)) or not _SAFE_PATH_RE.fullmatch(executable):
            raise ValueError("Unsafe path for the Codex command-line shim")
        args = [
            executable,
            "exec",
            "--skip-git-repo-check",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "-C",
            str(folder),
            "--model",
            model,
        ]
        if schema is not None:
            path = folder.parent / "schema.json"
            path.write_text(json.dumps(schema), encoding="utf-8")
            args.extend(["--output-schema", str(path)])
        return [*args, "-"]
