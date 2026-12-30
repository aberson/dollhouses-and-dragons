"""Claude subscription adapter with tools, MCP, persistence and user settings disabled."""

import json
import shutil
from pathlib import Path
from typing import Any

from dnd.ai.text_cli import TextCli


class ClaudeTextProvider(TextCli):
    provider = "claude"

    def command(self, folder: Path, model: str, schema: dict[str, Any] | None) -> list[str]:
        executable = shutil.which("claude")
        if not executable:
            raise FileNotFoundError("Claude command-line tool missing")
        args = [
            executable,
            "-p",
            "--model",
            model,
            "--tools",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--setting-sources",
            "project",
            "--output-format",
            "json",
        ]
        if schema is not None:
            args.extend(["--json-schema", json.dumps(schema)])
        return args

    def environment(self) -> dict[str, str]:
        env = super().environment()
        for key in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID"):
            env.pop(key, None)
        return env

    def parse(self, output: str) -> str:
        try:
            envelope = json.loads(output)
        except ValueError:
            return output.strip()
        if isinstance(envelope, dict):
            if envelope.get("is_error"):
                raise RuntimeError("Claude reported a text generation failure")
            if envelope.get("structured_output") is not None:
                return json.dumps(envelope["structured_output"])
            if isinstance(envelope.get("result"), str):
                return str(envelope["result"])
        return output.strip()
