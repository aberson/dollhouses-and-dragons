"""Token issuance and validation backed by the ``auth_tokens`` table.

Adapted from the toybox project (MIT), same author.

Tokens are random URL-safe strings (``secrets.token_urlsafe(32)``: 32 random bytes, URL-safe
base64). Only the SHA-256 hash of the token is persisted; the plaintext is returned to the caller
exactly once and never stored. Validation hashes the incoming plaintext, looks up the row, and
rejects anything that is missing, revoked, or expired.

Two scopes:

* ``parent`` - issued by ``POST /api/auth/pin/setup`` and ``POST /api/auth/pin/login``
* ``child`` - issued by pairing; bound to ``campaign_id``, ``session_id`` and ``seat``, and
  revoked (:func:`revoke_session_tokens`) when that session ends

A client sends its token in the :data:`TOKEN_HEADER` request header and nowhere else (the
frontend's ``shared/api.ts`` mirrors the name; a test compares the two).

``last_used_at`` is written at most once per :data:`LAST_USED_WRITE_INTERVAL` per token, so a
polling client does not take the SQLite write lock on every request. Expired and revoked rows are
deleted by :func:`prune_tokens` (at startup and on each sign-in).

Times are stored as ISO-8601 UTC strings with a trailing ``Z``.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Final

# The one request header a token is read from (never the URL, a cookie or ``Authorization``).
TOKEN_HEADER: Final = "X-Dnd-Token"
DEFAULT_TOKEN_TTL: Final = timedelta(hours=24)
LAST_USED_WRITE_INTERVAL: Final = timedelta(minutes=1)
TOKEN_BYTES: Final = 32
# ``secrets.token_urlsafe(32)`` yields 43 characters of the URL-safe base64 alphabet (no padding).
TOKEN_RE: Final = re.compile(r"^[A-Za-z0-9_-]{43}$")


class TokenScope(StrEnum):
    """Scopes recognised by :func:`validate_token`."""

    parent = "parent"
    child = "child"


@dataclass(frozen=True, slots=True)
class IssuedToken:
    """Plaintext token plus the persisted metadata.

    The plaintext is returned exactly once - by :func:`issue_token` - and never stored.
    """

    token: str
    token_hash: str
    scope: TokenScope
    campaign_id: str | None
    session_id: str | None
    seat: str | None
    expires_at: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class TokenSubject:
    """The subject identified by a validated token."""

    scope: TokenScope
    campaign_id: str | None = None
    session_id: str | None = None
    seat: str | None = None
    # When the token stops being valid (``None`` only for a subject built by hand).
    expires_at: datetime | None = None


class TokenError(Exception):
    """Raised when a presented token is missing, malformed, unknown, revoked, or expired."""


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


def _isoformat_z(value: datetime) -> str:
    """ISO-8601 UTC with a trailing ``Z``."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_iso(value: str) -> datetime:
    """Parse the ``Z``-suffixed ISO timestamps written by :func:`_isoformat_z`."""
    raw = value.replace("Z", "+00:00") if value.endswith("Z") else value
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def hash_token(token: str) -> str:
    """Return the lowercase hex SHA-256 of ``token``."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_well_formed(token: str) -> bool:
    """True when ``token`` has the shape :func:`issue_token` produces."""
    return TOKEN_RE.fullmatch(token) is not None


def issue_token(
    conn: sqlite3.Connection,
    scope: TokenScope | str,
    *,
    campaign_id: str | None = None,
    session_id: str | None = None,
    seat: str | None = None,
    ttl: timedelta = DEFAULT_TOKEN_TTL,
    now: datetime | None = None,
) -> IssuedToken:
    """Generate a new token, persist its hash, and return the plaintext bundle."""
    canonical = TokenScope(scope)
    issued_at = _now(now)
    expires_at = issued_at + ttl
    plaintext = secrets.token_urlsafe(TOKEN_BYTES)
    digest = hash_token(plaintext)

    with conn:
        conn.execute(
            "INSERT INTO auth_tokens "
            "(token_hash, scope, campaign_id, session_id, seat, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                digest,
                canonical.value,
                campaign_id,
                session_id,
                seat,
                _isoformat_z(issued_at),
                _isoformat_z(expires_at),
            ),
        )

    return IssuedToken(
        token=plaintext,
        token_hash=digest,
        scope=canonical,
        campaign_id=campaign_id,
        session_id=session_id,
        seat=seat,
        expires_at=expires_at,
        created_at=issued_at,
    )


def validate_token(
    conn: sqlite3.Connection,
    token: str,
    *,
    now: datetime | None = None,
) -> TokenSubject:
    """Look up ``token`` (plaintext) and return its subject metadata.

    Raises :class:`TokenError` if the token is missing, malformed, unknown, revoked, or past its
    ``expires_at``. On success ``last_used_at`` is bumped when it is older than
    :data:`LAST_USED_WRITE_INTERVAL` (or unset).
    """
    if not token:
        raise TokenError("missing token")
    if not is_well_formed(token):
        raise TokenError("malformed token")
    digest = hash_token(token)
    row = conn.execute(
        "SELECT scope, campaign_id, session_id, seat, expires_at, last_used_at, revoked_at "
        "FROM auth_tokens WHERE token_hash = ?",
        (digest,),
    ).fetchone()
    if row is None:
        raise TokenError("unknown token")
    if row["revoked_at"] is not None:
        raise TokenError("token revoked")
    expires_at = _parse_iso(row["expires_at"])
    current = _now(now)
    if expires_at <= current:
        raise TokenError("token expired")
    try:
        scope = TokenScope(row["scope"])
    except ValueError as exc:  # a row edited by hand; the CHECK constraint normally stops this
        raise TokenError("unknown scope") from exc

    last_used = row["last_used_at"]
    if last_used is None or current - _parse_iso(last_used) >= LAST_USED_WRITE_INTERVAL:
        with conn:
            conn.execute(
                "UPDATE auth_tokens SET last_used_at = ? WHERE token_hash = ?",
                (_isoformat_z(current), digest),
            )

    return TokenSubject(
        scope=scope,
        campaign_id=row["campaign_id"],
        session_id=row["session_id"],
        seat=row["seat"],
        expires_at=expires_at,
    )


def revoke_token(conn: sqlite3.Connection, token_hash: str, *, now: datetime | None = None) -> bool:
    """Set ``revoked_at`` on ``token_hash``. Returns True if a row was updated."""
    revoked_at = _isoformat_z(_now(now))
    with conn:
        cur = conn.execute(
            "UPDATE auth_tokens SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
            (revoked_at, token_hash),
        )
    return cur.rowcount > 0


def revoke_session_tokens(
    conn: sqlite3.Connection,
    campaign_id: str,
    session_id: str,
    *,
    now: datetime | None = None,
) -> int:
    """Revoke every live child token bound to a session (it has ended); returns the count."""
    revoked_at = _isoformat_z(_now(now))
    with conn:
        cur = conn.execute(
            "UPDATE auth_tokens SET revoked_at = ? WHERE scope = ? AND campaign_id = ? "
            "AND session_id = ? AND revoked_at IS NULL",
            (revoked_at, TokenScope.child.value, campaign_id, session_id),
        )
    return cur.rowcount


def live_child_seats(
    conn: sqlite3.Connection,
    campaign_id: str,
    session_id: str,
    *,
    now: datetime | None = None,
) -> list[str]:
    """The seats of a session (``party`` included) that hold a live child token, sorted."""
    rows = conn.execute(
        "SELECT DISTINCT seat FROM auth_tokens WHERE scope = ? AND campaign_id = ? "
        "AND session_id = ? AND revoked_at IS NULL AND expires_at > ? AND seat IS NOT NULL "
        "ORDER BY seat",
        (TokenScope.child.value, campaign_id, session_id, _isoformat_z(_now(now))),
    ).fetchall()
    return [str(row["seat"]) for row in rows]


def prune_tokens(conn: sqlite3.Connection, *, now: datetime | None = None) -> int:
    """Delete expired and revoked token rows; returns how many were deleted.

    A deleted row validates as an unknown token, which is refused exactly like an expired or
    revoked one.
    """
    with conn:
        cur = conn.execute(
            "DELETE FROM auth_tokens WHERE expires_at <= ? OR revoked_at IS NOT NULL",
            (_isoformat_z(_now(now)),),
        )
    return cur.rowcount


__all__ = [
    "DEFAULT_TOKEN_TTL",
    "LAST_USED_WRITE_INTERVAL",
    "TOKEN_BYTES",
    "TOKEN_HEADER",
    "TOKEN_RE",
    "IssuedToken",
    "TokenError",
    "TokenScope",
    "TokenSubject",
    "hash_token",
    "is_well_formed",
    "issue_token",
    "live_child_seats",
    "prune_tokens",
    "revoke_session_tokens",
    "revoke_token",
    "validate_token",
]
