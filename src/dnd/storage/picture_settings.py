"""Persistent pacing preferences; the interval starts from each session's options."""

from __future__ import annotations

import json
from contextlib import closing
from typing import Any

from dnd.config import DEFAULT_PICTURE_INTERVAL_S, MAX_PICTURE_INTERVAL_S, MIN_PICTURE_INTERVAL_S
from dnd.db import connect, db_path
from dnd.storage.paths import DataPaths
from dnd.storage.sessions import read_session


def picture_values(
    paths: DataPaths, key: tuple[str, str] | None, changes: dict[str, Any] | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    options = read_session(paths, *key)["options"] if key else {}
    interval = options.get("picture_interval_s", DEFAULT_PICTURE_INTERVAL_S)
    values = {
        "picture_interval_s": min(MAX_PICTURE_INTERVAL_S, max(MIN_PICTURE_INTERVAL_S, interval)),
        "pictures_paused": False,
        "mic_paused": False,
    }
    interval_key = "/".join((*key, "picture_interval_s")) if key else "picture_interval_s"
    keys = {
        "picture_interval_s": interval_key,
        "pictures_paused": "pictures_paused",
        "mic_paused": "mic_paused",
    }
    with closing(connect(db_path(paths.data_dir))) as db, db:
        for name, column in keys.items():
            if changes and name in changes:
                db.execute(
                    "INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
                    (column, json.dumps(changes[name])),
                )
            row = db.execute("SELECT value FROM settings WHERE key = ?", (column,)).fetchone()
            if row:
                values[name] = json.loads(row["value"])
    return values, options
