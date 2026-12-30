"""FastAPI auth dependency: require a token whose scope is in a set.

Adapted from the toybox project (MIT), same author.

The dependency reads the token from the :data:`dnd.core.auth.TOKEN_HEADER` request header and
validates it against the ``auth_tokens`` table. That header is the only place a token is read
from: not ``Authorization`` (the client never sends it), not a cookie and never the URL query
string. On success it returns the
:class:`dnd.core.auth.TokenSubject`; on failure it raises an :class:`AppError` with a stable
code (401 ``auth_required`` / ``auth_invalid``, 403 ``auth_scope_forbidden``).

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

from dnd.core.auth import TOKEN_HEADER, TokenError, TokenScope, TokenSubject, validate_token
from dnd.core.errors import AuthInvalidError, AuthRequiredError, AuthScopeForbiddenError
from dnd.db import connect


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


def _extract_token(x_dnd_token: str | None) -> str:
    if x_dnd_token is not None:
        candidate = x_dnd_token.strip()
        if candidate:
            return candidate
    raise AuthRequiredError("a parent token is required")


class RequireScope:
    """Callable FastAPI dependency that enforces a scope set."""

    def __init__(self, allowed: Iterable[TokenScope]) -> None:
        self._allowed = frozenset(allowed)

    def __call__(
        self,
        conn: AuthDb,
        x_dnd_token: Annotated[str | None, Header(alias=TOKEN_HEADER)] = None,
    ) -> TokenSubject:
        plaintext = _extract_token(x_dnd_token)
        try:
            subject = validate_token(conn, plaintext)
        except TokenError as exc:
            raise AuthInvalidError("the token is not valid") from exc
        if subject.scope not in self._allowed:
            raise AuthScopeForbiddenError("this token may not use this route")
        return subject


require_parent: Final = RequireScope({TokenScope.parent})

Parent = Annotated[TokenSubject, Depends(require_parent)]


__all__ = ["AuthDb", "Parent", "RequireScope", "get_auth_db", "require_parent"]
