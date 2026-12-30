"""Session folders: ids, ``session.json``, options and the one-open-session rule."""

from __future__ import annotations

import json
from typing import Annotated, Any, Final, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from dnd.config import DEFAULT_PICTURE_INTERVAL_S, MAX_PLAYERS, MIN_PLAYERS
from dnd.core.errors import SessionNotFoundError
from dnd.game.state import STATUS_ENDED, STATUS_LOBBY
from dnd.storage.atomic import read_json, write_json_atomic
from dnd.storage.campaigns import (
    add_session_to_index,
    clean_name,
    list_campaign_ids,
    read_campaign,
)
from dnd.storage.paths import (
    SESSION_ID_RE,
    DataPaths,
    session_id_for,
    session_number,
    validate_campaign_id,
    validate_session_id,
)

ViewMode = Literal["per-child", "party"]
Difficulty = Literal["gentle", "medium", "tricky"]

VIEW_MODES: Final[tuple[str, ...]] = get_args(ViewMode)
DIFFICULTIES: Final[tuple[str, ...]] = get_args(Difficulty)

# The session.json fields that follow the event log (the log wins when they disagree).
LIFECYCLE_FIELDS: Final = ("status", "started_at", "ended_at")

SeedText = Annotated[StrictStr, Field(max_length=200)]


class AdventureSeed(BaseModel):
    """The optional "dungeon maker": free-text fields plus a difficulty level."""

    model_config = ConfigDict(extra="forbid")

    setting: SeedText | None = None
    terrain: SeedText | None = None
    inhabitants: SeedText | None = None
    difficulty: Difficulty | None = None
    creature: SeedText | None = None


class SessionOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    whisper: StrictBool
    players: Annotated[StrictInt, Field(ge=MIN_PLAYERS, le=MAX_PLAYERS)]
    view_mode: ViewMode
    picture_interval_s: Annotated[StrictInt, Field(gt=0)] = DEFAULT_PICTURE_INTERVAL_S
    seed: AdventureSeed | None = None


def read_session(paths: DataPaths, campaign_id: str, session_id: str) -> dict[str, Any]:
    file = paths.session_file(validate_campaign_id(campaign_id), validate_session_id(session_id))
    if not file.is_file():
        raise SessionNotFoundError("session not found")
    try:
        data = read_json(file)  # retries while Windows briefly refuses the read
    except FileNotFoundError as exc:
        raise SessionNotFoundError("session not found") from exc
    except (json.JSONDecodeError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict):
        raise SessionNotFoundError("session record is unreadable")
    return data


def write_session(paths: DataPaths, record: dict[str, Any]) -> None:
    file = paths.session_file(record["campaign_id"], record["id"])
    write_json_atomic(file, record)


def update_session_record(
    paths: DataPaths, campaign_id: str, session_id: str, changes: dict[str, Any]
) -> bool:
    """Merge ``changes`` into ``session.json`` (atomically); returns whether anything changed."""
    record = read_session(paths, campaign_id, session_id)
    if all(record.get(key) == value for key, value in changes.items()):
        return False
    record.update(changes)
    write_session(paths, record)
    return True


def list_session_ids(paths: DataPaths, campaign_id: str) -> list[str]:
    folder = paths.sessions_dir(campaign_id)
    if not folder.is_dir():
        return []
    return sorted(
        e.name for e in folder.iterdir() if e.is_dir() and SESSION_ID_RE.fullmatch(e.name)
    )


def next_session_number(paths: DataPaths, campaign_id: str) -> int:
    ids = list_session_ids(paths, campaign_id)
    return max((session_number(s) for s in ids), default=0) + 1


def find_open_sessions(paths: DataPaths) -> list[tuple[str, str]]:
    """Every session, in any campaign, whose ``session.json`` status is not ended.

    ``Engine`` checks each one against its event log before trusting it (the log wins).
    """
    found: list[tuple[str, str]] = []
    for cid in list_campaign_ids(paths):
        for sid in list_session_ids(paths, cid):
            try:
                record = read_session(paths, cid, sid)
            except SessionNotFoundError:
                continue
            if record.get("status") != STATUS_ENDED:
                found.append((cid, sid))
    return found


def create_session_files(
    paths: DataPaths, campaign_id: str, name: object, options: SessionOptions, now: str
) -> dict[str, Any]:
    """Create the next ``session-NNN`` folder with ``session.json`` and an empty event log.

    The caller (``Engine.create_session``) holds the engine's session lock and has already
    checked the open-session rule.
    """
    display = clean_name(name)
    read_campaign(paths, campaign_id)  # 404 for an unknown campaign
    sessions_dir = paths.sessions_dir(campaign_id)
    sessions_dir.mkdir(parents=True, exist_ok=True)
    number = next_session_number(paths, campaign_id)
    while True:
        session_id = session_id_for(number)
        folder = paths.session_dir(campaign_id, session_id)
        try:
            folder.mkdir(exist_ok=False)
        except FileExistsError:
            number += 1
            continue
        break
    paths.images_dir(campaign_id, session_id).mkdir(exist_ok=True)
    paths.events_file(campaign_id, session_id).touch(exist_ok=False)
    record: dict[str, Any] = {
        "id": session_id,
        "campaign_id": campaign_id,
        "name": display,
        "options": options.model_dump(mode="json"),
        "status": STATUS_LOBBY,
        "created_at": now,
        "started_at": None,
        "ended_at": None,
    }
    write_session(paths, record)
    add_session_to_index(paths, campaign_id, session_id, display)
    return record
