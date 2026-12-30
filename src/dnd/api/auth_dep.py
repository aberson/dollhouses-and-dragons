"""FastAPI auth dependency: require a token whose scope is in a set.

Adapted from the toybox project (MIT), same author.

The dependency reads the token from the :data:`dnd.core.auth.TOKEN_HEADER` request header and
validates it against the ``auth_tokens`` table. That header is the only place a token is read
from: not ``Authorization`` (the client never sends it), not a cookie and never the URL query
string. On success it returns the
:class:`dnd.core.auth.TokenSubject`; on failure it raises an :class:`AppError` with a stable
code (401 ``auth_required`` / ``auth_invalid``, 403 ``auth_scope_forbidden``).

A ``child`` token is accepted only while the session it was paired with is the open session
(:func:`child_session_is_open`); when that session ends its child tokens are also revoked. Token
expiry is checked against ``app.state.auth_now`` (the real clock unless a test replaces it).

This module also owns :func:`get_auth_db` so :mod:`dnd.api.auth` depends on this module rather
than the reverse (avoids an import cycle). The database file comes from ``app.state.db_path``,
set by :func:`dnd.app.create_app` from the configured data directory.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Annotated, Final

from fastapi import Depends, Header, Request

from dnd.api.deps import get_engine
from dnd.clock import AuthClock, utc_now
from dnd.core.auth import TOKEN_HEADER, TokenError, TokenScope, TokenSubject, validate_token
from dnd.core.errors import AuthInvalidError, AuthRequiredError, AuthScopeForbiddenError
from dnd.db import connect
from dnd.game.engine import Engine


def get_auth_db(request: Request) -> Iterator[sqlite3.Connection]:
    """FastAPI dependency: yield an auth SQLite connection, closed after the request.

    ``check_same_thread=False`` is required because FastAPI may run the generator setup, a sync
    handler body and the teardown on different threadpool workers.
    """
    path = request.app.state.db_path
    assert isinstance(path, Path)
    conn = connect(path, check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()


AuthDb = Annotated[sqlite3.Connection, Depends(get_auth_db)]


def get_auth_now(request: Request) -> AuthClock:
    """The auth clock on ``app.state`` (token and pairing-code expiry)."""
    clock = getattr(request.app.state, "auth_now", utc_now)
    assert callable(clock)
    return clock


AuthNow = Annotated[AuthClock, Depends(get_auth_now)]


def child_session_is_open(engine: Engine, subject: TokenSubject) -> bool:
    """True when ``subject``'s session is the one open session (blocking: reads files)."""
    if subject.campaign_id is None or subject.session_id is None:
        return False
    return engine.current_session_snapshot() == (subject.campaign_id, subject.session_id)


def _extract_token(x_dnd_token: str | None) -> str:
    if x_dnd_token is not None:
        candidate = x_dnd_token.strip()
        if candidate:
            return candidate
    raise AuthRequiredError("a token is required")


class RequireScope:
    """Callable FastAPI dependency that enforces a scope set."""

    def __init__(self, allowed: Iterable[TokenScope]) -> None:
        self._allowed = frozenset(allowed)

    def __call__(
        self,
        request: Request,
        conn: AuthDb,
        now: AuthNow,
        x_dnd_token: Annotated[str | None, Header(alias=TOKEN_HEADER)] = None,
    ) -> TokenSubject:
        plaintext = _extract_token(x_dnd_token)
        try:
            subject = validate_token(conn, plaintext, now=now())
        except TokenError as exc:
            raise AuthInvalidError("the token is not valid") from exc
        if subject.scope not in self._allowed:
            raise AuthScopeForbiddenError("this token may not use this route")
        if subject.scope is TokenScope.child and not child_session_is_open(
            get_engine(request), subject
        ):
            raise AuthInvalidError("the session this device was paired with has ended")
        return subject


require_parent: Final = RequireScope({TokenScope.parent})
require_child: Final = RequireScope({TokenScope.child})

Parent = Annotated[TokenSubject, Depends(require_parent)]
Child = Annotated[TokenSubject, Depends(require_child)]


__all__ = [
    "AuthDb",
    "AuthNow",
    "Child",
    "Parent",
    "RequireScope",
    "child_session_is_open",
    "get_auth_db",
    "get_auth_now",
    "require_child",
    "require_parent",
]
