"""Campaign folders: ids from names, ``campaign.json`` and the saved characters."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from slugify import slugify

from dnd.config import MAX_NAME_LENGTH
from dnd.core.errors import CampaignNotFoundError, InvalidNameError
from dnd.game.state import GameState
from dnd.storage.atomic import read_json, write_bytes_atomic, write_json_atomic
from dnd.storage.images import image_id_for, write_picture
from dnd.storage.paths import (
    CAMPAIGN_FALLBACK_ID,
    CAMPAIGN_ID_RE,
    CHARACTER_FALLBACK_ID,
    CHARACTER_ID_RE,
    MAX_SLUG_LENGTH,
    SESSION_ID_RE,
    SLUG_ID_RE,
    DataPaths,
    is_reserved_device_name,
    validate_campaign_id,
)

# Room left for a collision suffix such as "-999".
_SUFFIX_ROOM = 8
_MAX_COLLISION_SUFFIX = 9999


def clean_name(name: object) -> str:
    """Trim a display name and refuse empty or overlong names."""
    if not isinstance(name, str):
        raise InvalidNameError("name must be text")
    cleaned = " ".join(name.split())
    if not cleaned:
        raise InvalidNameError("name must not be empty")
    if len(cleaned) > MAX_NAME_LENGTH:
        raise InvalidNameError(f"name must be at most {MAX_NAME_LENGTH} characters")
    return cleaned


def base_slug(name: str, fallback: str) -> str:
    """Slugify ``name`` (python-slugify); an empty or unusable slug becomes ``fallback``.

    The result may still be a Windows reserved device name; :func:`id_candidates` skips it.
    """
    slug = slugify(name, max_length=MAX_SLUG_LENGTH - _SUFFIX_ROOM, word_boundary=False)
    slug = slug.strip("-")
    if slug and (SLUG_ID_RE.fullmatch(slug) or is_reserved_device_name(slug)):
        return slug
    return fallback


def id_candidates(base: str) -> Iterator[str]:
    """``base``, ``base-2``, ``base-3`` ... leaving out any the id pattern refuses.

    A reserved device name such as ``nul`` is treated like an id that is already taken, so the
    suffix rule turns it into ``nul-2``.
    """
    for n in range(1, _MAX_COLLISION_SUFFIX + 1):
        candidate = base if n == 1 else f"{base}-{n}"
        if SLUG_ID_RE.fullmatch(candidate):
            yield candidate


def campaign_id_for(name: str) -> str:
    """The id a new campaign called ``name`` gets when nothing else is taken."""
    return next(id_candidates(base_slug(name, CAMPAIGN_FALLBACK_ID)))


def character_id_for(name: str) -> str:
    return next(id_candidates(base_slug(name, CHARACTER_FALLBACK_ID)))


@dataclass(frozen=True)
class CampaignSummary:
    id: str
    name: str
    sessions: int


def create_campaign(paths: DataPaths, name: object, now: str) -> dict[str, Any]:
    """Create a new campaign folder; a taken id gets ``-2``, ``-3`` ... and is never reused."""
    display = clean_name(name)
    base = base_slug(display, CAMPAIGN_FALLBACK_ID)
    campaigns_dir = paths.campaigns_dir
    campaigns_dir.mkdir(parents=True, exist_ok=True)
    for candidate in id_candidates(base):
        folder = paths.campaign_dir(candidate)
        try:
            folder.mkdir(exist_ok=False)
        except FileExistsError:
            continue
        break
    else:  # pragma: no cover - would need ten thousand campaigns with one name
        raise InvalidNameError("too many campaigns with this name")
    paths.characters_dir(candidate).mkdir(exist_ok=True)
    paths.sessions_dir(candidate).mkdir(exist_ok=True)
    record: dict[str, Any] = {
        "id": candidate,
        "name": display,
        "created_at": now,
        "story_so_far": "",
        "sessions": [],
    }
    write_json_atomic(paths.campaign_file(candidate), record)
    return record


def read_campaign(paths: DataPaths, campaign_id: str) -> dict[str, Any]:
    file = paths.campaign_file(validate_campaign_id(campaign_id))
    if not file.is_file():
        raise CampaignNotFoundError("campaign not found")
    try:
        data = read_json(file)  # retries while Windows briefly refuses the read
    except FileNotFoundError as exc:
        raise CampaignNotFoundError("campaign not found") from exc
    except (json.JSONDecodeError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict):
        raise CampaignNotFoundError("campaign record is unreadable")
    return data


def write_campaign(paths: DataPaths, record: dict[str, Any]) -> None:
    write_json_atomic(paths.campaign_file(validate_campaign_id(record["id"])), record)


def add_session_to_index(paths: DataPaths, campaign_id: str, session_id: str, name: str) -> None:
    record = read_campaign(paths, campaign_id)
    sessions = [s for s in record.get("sessions", []) if s.get("id") != session_id]
    sessions.append({"id": session_id, "name": name})
    sessions.sort(key=lambda s: str(s.get("id")))
    record["sessions"] = sessions
    write_campaign(paths, record)


def list_campaign_ids(paths: DataPaths) -> list[str]:
    root = paths.campaigns_dir
    if not root.is_dir():
        return []
    ids = [
        entry.name
        for entry in root.iterdir()
        if entry.is_dir() and CAMPAIGN_ID_RE.fullmatch(entry.name)
    ]
    return sorted(ids)


def count_sessions(paths: DataPaths, campaign_id: str) -> int:
    folder = paths.sessions_dir(campaign_id)
    if not folder.is_dir():
        return 0
    return sum(1 for e in folder.iterdir() if e.is_dir() and SESSION_ID_RE.fullmatch(e.name))


def list_campaigns(paths: DataPaths) -> list[CampaignSummary]:
    out: list[CampaignSummary] = []
    for cid in list_campaign_ids(paths):
        try:
            record = read_campaign(paths, cid)
        except CampaignNotFoundError:
            continue
        out.append(
            CampaignSummary(
                id=cid, name=str(record.get("name", cid)), sessions=count_sessions(paths, cid)
            )
        )
    return out


def list_characters(paths: DataPaths, campaign_id: str) -> list[dict[str, Any]]:
    """Saved characters of a campaign: ``character_id``, ``name`` and whether an avatar exists."""
    folder = paths.characters_dir(campaign_id)
    if not folder.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for entry in sorted(folder.glob("*.json")):
        character_id = entry.stem
        if not CHARACTER_ID_RE.fullmatch(character_id):
            continue
        data = read_json(paths.character_file(campaign_id, character_id))
        if not isinstance(data, dict):
            continue
        out.append(
            {
                "character_id": character_id,
                "name": str(data.get("name", character_id)),
                "has_avatar": paths.character_avatar(campaign_id, character_id).is_file(),
            }
        )
    return out


def avatar_url(campaign_id: str, character_id: str) -> str:
    return f"/api/files/{campaign_id}/characters/{character_id}"


def save_story(paths: DataPaths, cid: str, summary: str, sid: str | None = None) -> None:
    campaign = read_campaign(paths, cid)
    if sid is not None:
        if campaign.get("story_session", "") > sid:
            return
        campaign["story_session"] = sid
    campaign["story_so_far"] = summary
    write_campaign(paths, campaign)


def save_characters(paths: DataPaths, cid: str, sid: str, state: GameState) -> None:
    for player in state.players:
        character = player["character_id"]
        if not character:
            continue
        path = paths.character_file(cid, character)
        record = read_json(path) if path.exists() else {}
        record.update(character_id=character, name=player["name"])
        image_id = player["avatar_image_id"]
        if image_id and image_id in state.approved_images:
            avatar = paths.character_avatar(cid, character)
            write_bytes_atomic(avatar, paths.image_file(cid, sid, image_id).read_bytes())
            record.update(avatar=avatar.name, approved_avatar_id=image_id)
        write_json_atomic(path, record)


def returning_avatar(paths: DataPaths, key: tuple[str, str], character: str) -> str | None:
    """Copy only an avatar recorded at a completed character save into this session."""
    record = paths.character_file(key[0], character)
    if not record.is_file():
        return None
    saved = read_json(record)
    image_id = saved.get("approved_avatar_id")
    avatar = paths.character_avatar(key[0], character)
    if not avatar.is_file():
        return None
    data = avatar.read_bytes()
    if image_id_for(data) != image_id:
        return None
    return write_picture(paths.images_dir(*key), data)
