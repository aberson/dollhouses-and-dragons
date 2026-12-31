"""Settings shared by the parent API, microphone, picture timer and suggester."""

from __future__ import annotations

import json
from contextlib import closing
from typing import Any

from dnd.ai.prompts import PICTURE_RULES
from dnd.config import SETTING_LIMITS, TEXT_DEFAULTS
from dnd.db import connect, db_path
from dnd.storage.paths import DataPaths
from dnd.storage.sessions import read_session


def settings_values(
    paths: DataPaths, key: tuple[str, str] | None, changes: dict[str, Any] | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    options = read_session(paths, *key)["options"] if key else {}
    values: dict[str, Any] = {k: v["default"] for k, v in SETTING_LIMITS.items()}
    limits = SETTING_LIMITS["picture_interval_s"]
    interval = options.get("picture_interval_s", limits["default"])
    values.update(
        picture_interval_s=min(limits["max"], max(limits["min"], interval)),
        picture_style="",
        pictures_paused=True,
        suggestions_paused=False,
        mic_paused=False,
    )
    values.update(dict.fromkeys(PICTURE_RULES, True))
    columns = {name: name for name in values}
    for field in ("picture_interval_s", "pictures_paused"):
        columns[field] = "/".join((*key, field)) if key else f"no-session/{field}"
    models = dict(TEXT_DEFAULTS)
    with closing(connect(db_path(paths.data_dir))) as db, db:
        if changes:
            for name, value in changes.items():
                rows = (
                    [(f"text_models/{task}", pair) for task, pair in value.items()]
                    if name == "text_models"
                    else [(columns[name], value)]
                )
                db.executemany(
                    "INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
                    [(col, json.dumps(val)) for col, val in rows],
                )
        keys = [*columns.values(), *(f"text_models/{task}" for task in models)]
        placeholders = ",".join("?" for _ in keys)
        stored = dict(
            db.execute(f"SELECT key,value FROM settings WHERE key IN ({placeholders})", keys)
        )
        for name, col in columns.items():
            if col in stored:
                values[name] = json.loads(stored[col])
        for task in models:
            if f"text_models/{task}" in stored:
                models[task] = json.loads(stored[f"text_models/{task}"])
    values["text_models"] = models
    return values, options
