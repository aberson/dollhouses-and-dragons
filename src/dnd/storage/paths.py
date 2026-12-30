"""Folder layout, id patterns and the inside-the-data-directory check.

The id regular expressions are defined here once. Every id that arrives from a URL or a function
argument is checked against its pattern before any filesystem access, and every resolved path is
checked to be inside the data directory before use.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Final

from dnd.core.errors import InvalidIdError, PathOutsideDataError

# Windows device names. A file or folder with one of these names (in any case, with or without
# an extension such as ``con.json``, with trailing dots or spaces) opens the device instead, so
# none of them may ever become a path part. The superscript digit forms are reserved too.
WINDOWS_RESERVED_NAMES: Final = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"{prefix}{digit}" for prefix in ("com", "lpt") for digit in "0123456789\u00b9\u00b2\u00b3"}
)


def is_reserved_device_name(name: str) -> bool:
    """True when Windows would treat ``name`` as a device (``NUL``, ``con.json``, ``aux .txt``)."""
    stem = name.split(".", 1)[0].rstrip(" .").lower()
    return stem in WINDOWS_RESERVED_NAMES


# Slug ids: lowercase letters and digits in hyphen-separated groups, at most 64 characters, and
# never a reserved device name. One pattern serves campaign and character ids.
_SLUG: Final = r"[a-z0-9]+(?:-[a-z0-9]+)*"
_RESERVED_ALTERNATION: Final = "|".join(re.escape(n) for n in sorted(WINDOWS_RESERVED_NAMES))
MAX_SLUG_LENGTH: Final = 64

SLUG_ID_RE: Final = re.compile(
    rf"^(?=.{{1,{MAX_SLUG_LENGTH}}}$)(?!(?:{_RESERVED_ALTERNATION})$){_SLUG}$"
)
CAMPAIGN_ID_RE: Final = SLUG_ID_RE
CHARACTER_ID_RE: Final = SLUG_ID_RE
SESSION_ID_RE: Final = re.compile(r"^session-(?!000)[0-9]{3}$")
SEAT_RE: Final = re.compile(r"^p[1-8]$")
PICK_SEAT_RE: Final = re.compile(r"^(?:p[1-8]|party)$")
SUGGESTION_ID_RE: Final = re.compile(r"^sug-[1-9][0-9]{0,9}$")
ACTION_SET_ID_RE: Final = re.compile(r"^act-[1-9][0-9]{0,9}$")
JOB_ID_RE: Final = re.compile(r"^job-[1-9][0-9]{0,9}$")
IMAGE_ID_RE: Final = re.compile(r"^img-[0-9a-f]{12}\.jpg$")

CAMPAIGN_FALLBACK_ID: Final = "campaign"
CHARACTER_FALLBACK_ID: Final = "character"

CAMPAIGNS_DIRNAME: Final = "campaigns"
CAMPAIGN_FILE: Final = "campaign.json"
CHARACTERS_DIRNAME: Final = "characters"
SESSIONS_DIRNAME: Final = "sessions"
SESSION_FILE: Final = "session.json"
EVENTS_FILE: Final = "events.jsonl"
TRANSCRIPT_FILE: Final = "transcript.jsonl"
IMAGES_DIRNAME: Final = "images"
SUMMARY_FILE: Final = "summary.md"


def _validate(value: object, pattern: re.Pattern[str], kind: str) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise InvalidIdError(f"invalid {kind} id")
    return value


def validate_campaign_id(value: object) -> str:
    return _validate(value, CAMPAIGN_ID_RE, "campaign")


def validate_session_id(value: object) -> str:
    return _validate(value, SESSION_ID_RE, "session")


def validate_character_id(value: object) -> str:
    return _validate(value, CHARACTER_ID_RE, "character")


def validate_seat(value: object) -> str:
    return _validate(value, SEAT_RE, "seat")


def validate_pick_seat(value: object) -> str:
    return _validate(value, PICK_SEAT_RE, "seat")


def validate_suggestion_id(value: object) -> str:
    return _validate(value, SUGGESTION_ID_RE, "suggestion")


def validate_action_set_id(value: object) -> str:
    return _validate(value, ACTION_SET_ID_RE, "action set")


def validate_job_id(value: object) -> str:
    return _validate(value, JOB_ID_RE, "job")


def validate_image_id(value: object) -> str:
    return _validate(value, IMAGE_ID_RE, "image")


def session_id_for(number: int) -> str:
    if not 1 <= number <= 999:
        raise InvalidIdError("session number out of range")
    return f"session-{number:03d}"


def session_number(session_id: str) -> int:
    return int(validate_session_id(session_id).removeprefix("session-"))


def resolve_inside(data_dir: Path, relative: str | PurePath) -> Path:
    """Resolve ``relative`` under ``data_dir`` and refuse anything that escapes it.

    The one inside-a-folder check: :class:`DataPaths` uses it for the data directory and the app
    uses it for files served from the built frontend.

    Refused: absolute paths, Windows drive letters or UNC prefixes, ``..`` segments, any part
    that is a Windows reserved device name (``invalid_id``), and any path whose fully resolved
    form (after symlinks) is not inside the resolved data directory.
    """
    text = str(relative)
    if text == "" or "\x00" in text:
        raise PathOutsideDataError("empty or invalid path")
    win = PureWindowsPath(text)
    posix = PurePosixPath(text.replace("\\", "/"))
    if win.drive or win.root or win.is_absolute() or posix.is_absolute():
        raise PathOutsideDataError("absolute paths are not allowed")
    if ".." in win.parts or ".." in posix.parts:
        raise PathOutsideDataError("parent-directory segments are not allowed")
    if any(is_reserved_device_name(part) for part in posix.parts):
        raise InvalidIdError("reserved device names are not allowed")
    base = data_dir.resolve()
    candidate = (base / posix).resolve()
    if not candidate.is_relative_to(base):
        raise PathOutsideDataError("path is outside the allowed folder")
    return candidate


class DataPaths:
    """The section 3 folder layout. Every method validates its ids first."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir.resolve()

    def _join(self, *parts: str) -> Path:
        return resolve_inside(self.data_dir, PurePosixPath(*parts))

    @property
    def campaigns_dir(self) -> Path:
        return self._join(CAMPAIGNS_DIRNAME)

    def campaign_dir(self, campaign_id: str) -> Path:
        return self._join(CAMPAIGNS_DIRNAME, validate_campaign_id(campaign_id))

    def campaign_file(self, campaign_id: str) -> Path:
        return self._join(CAMPAIGNS_DIRNAME, validate_campaign_id(campaign_id), CAMPAIGN_FILE)

    def shelf_dir(self, campaign_id: str) -> Path:
        return self._join(CAMPAIGNS_DIRNAME, validate_campaign_id(campaign_id), "shelf")

    def shelf_file(self, campaign_id: str, image_id: str, *, metadata: bool = False) -> Path:
        name = validate_image_id(image_id)
        if metadata:
            name = name.removesuffix(".jpg") + ".json"
        return self._join(CAMPAIGNS_DIRNAME, validate_campaign_id(campaign_id), "shelf", name)

    def characters_dir(self, campaign_id: str) -> Path:
        return self._join(CAMPAIGNS_DIRNAME, validate_campaign_id(campaign_id), CHARACTERS_DIRNAME)

    def character_file(self, campaign_id: str, character_id: str) -> Path:
        return self._join(
            CAMPAIGNS_DIRNAME,
            validate_campaign_id(campaign_id),
            CHARACTERS_DIRNAME,
            f"{validate_character_id(character_id)}.json",
        )

    def character_avatar(self, campaign_id: str, character_id: str) -> Path:
        return self._join(
            CAMPAIGNS_DIRNAME,
            validate_campaign_id(campaign_id),
            CHARACTERS_DIRNAME,
            f"{validate_character_id(character_id)}.jpg",
        )

    def sessions_dir(self, campaign_id: str) -> Path:
        return self._join(CAMPAIGNS_DIRNAME, validate_campaign_id(campaign_id), SESSIONS_DIRNAME)

    def avatar_reference(self, campaign_id: str, session_id: str, name: str) -> Path:
        if not re.fullmatch(r"avatar-ref-[0-9a-f]{32}\.jpg", name):
            raise InvalidIdError("invalid avatar reference")
        return self._session_child(campaign_id, session_id, name)

    def session_dir(self, campaign_id: str, session_id: str) -> Path:
        return self._join(
            CAMPAIGNS_DIRNAME,
            validate_campaign_id(campaign_id),
            SESSIONS_DIRNAME,
            validate_session_id(session_id),
        )

    def _session_child(self, campaign_id: str, session_id: str, name: str) -> Path:
        return self._join(
            CAMPAIGNS_DIRNAME,
            validate_campaign_id(campaign_id),
            SESSIONS_DIRNAME,
            validate_session_id(session_id),
            name,
        )

    def session_file(self, campaign_id: str, session_id: str) -> Path:
        return self._session_child(campaign_id, session_id, SESSION_FILE)

    def events_file(self, campaign_id: str, session_id: str) -> Path:
        return self._session_child(campaign_id, session_id, EVENTS_FILE)

    def transcript_file(self, campaign_id: str, session_id: str) -> Path:
        return self._session_child(campaign_id, session_id, TRANSCRIPT_FILE)

    def images_dir(self, campaign_id: str, session_id: str) -> Path:
        return self._session_child(campaign_id, session_id, IMAGES_DIRNAME)

    def image_file(self, campaign_id: str, session_id: str, image_id: str) -> Path:
        return self._join(
            CAMPAIGNS_DIRNAME,
            validate_campaign_id(campaign_id),
            SESSIONS_DIRNAME,
            validate_session_id(session_id),
            IMAGES_DIRNAME,
            validate_image_id(image_id),
        )

    def summary_file(self, campaign_id: str, session_id: str) -> Path:
        return self._session_child(campaign_id, session_id, SUMMARY_FILE)
