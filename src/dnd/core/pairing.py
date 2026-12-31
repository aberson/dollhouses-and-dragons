"""Pairing codes: a 4-digit, single-use, 5-minute code that a child device trades for a token.

The flow:

1. The parent asks for a code for a seat (``p1``..``p8``) or ``party`` of the open session
   (:func:`issue_code`). Issuing a code for a seat drops that seat's earlier unused code.
2. The child device sends the code (:func:`redeem_code`). A live code (unused, younger than
   :data:`CODE_TTL`, for a session that is still open) is marked used in one conditional
   ``UPDATE``, so it works exactly once even when two requests race, and the caller issues a
   ``child`` token bound to the code's campaign, session and seat.

Codes come from :mod:`secrets` (a CSPRNG) and never collide with another live code (a colliding
draw is drawn again). Codes are stored as plain digits: hashing a 4-digit value protects nothing.
They are never logged.

Guessing is bounded by :class:`PairRateLimiter`: per peer, the PIN limiter's state machine
(:data:`PAIR_MAX_ATTEMPTS` wrong codes within :data:`PAIR_WINDOW_SECONDS` lock that peer out for
:data:`PAIR_LOCK_SECONDS`), and a global cap of :data:`GLOBAL_MAX_FAILURES_PER_MINUTE` wrong
codes per minute across all peers, which refuses every pairing attempt until it lapses.

On top of both, :data:`CANCEL_AFTER_FAILURES` wrong codes across all peers within one code's life
(:data:`CODE_TTL`) cancel every live code (:func:`cancel_live_codes`) and refuse pairing until the
parent issues a new code (:meth:`PairRateLimiter.issuing`). Issuing resets the count only when no
other code is live (after a cancellation, or once every earlier code is used or expired); while
earlier codes stay live the count keeps running, so re-issuing one seat's code gives guessers no
fresh budget against the others. So all peers together get fewer than ``CANCEL_AFTER_FAILURES``
guesses per pairing round, however many devices guess: under 0.2% against one live code, under
2% against all 9 seats (``p1``..``p8``, ``party``) live at once. One peer alone gets
``PAIR_MAX_ATTEMPTS`` guesses (0.05% against one code).

Every attempt runs under one lock, so the check, the lookup and the failure record cannot
interleave: a burst of simultaneous wrong codes cannot exceed any budget. State is in memory and
resets on restart (accepted for v0).
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from dnd.core.pin_rate_limit import KeyedPinRateLimiter, PinRateLimiter
from dnd.storage.paths import PICK_SEAT_RE

CODE_DIGITS: Final = 4
CODE_SPACE: Final = 10**CODE_DIGITS
CODE_TTL: Final = timedelta(minutes=5)
# The seat a shared (party) screen pairs as; ``p1``..``p8`` are the per-child seats.
PARTY_SEAT: Final = "party"
# The seats a code may be issued for: ``storage/paths.py``'s pick-seat pattern (p1..p8, party).
PAIR_SEAT_RE: Final = PICK_SEAT_RE
CODE_RE_PATTERN: Final = rf"^[0-9]{{{CODE_DIGITS}}}$"

PAIR_MAX_ATTEMPTS: Final = 5
PAIR_WINDOW_SECONDS: Final = 300.0
PAIR_LOCK_SECONDS: Final = 900.0
GLOBAL_MAX_FAILURES_PER_MINUTE: Final = 20
GLOBAL_WINDOW_SECONDS: Final = 60.0
# Wrong codes across all peers, within one code's life, that cancel every live code.
CANCEL_AFTER_FAILURES: Final = 20
CANCEL_WINDOW_SECONDS: Final = CODE_TTL.total_seconds()
# A colliding draw is drawn again; this many collisions in a row means the code space is full.
MAX_DRAWS: Final = 1000

CodeSource = Callable[[], str]
SessionOpenCheck = Callable[[str, str], bool]


class CodeSpaceExhaustedError(RuntimeError):
    """No free code could be drawn (every draw collided with a live code)."""


@dataclass(frozen=True, slots=True)
class IssuedCode:
    code: str
    campaign_id: str
    session_id: str
    seat: str
    created_at: datetime
    expires_at: datetime
    # Live codes of any seat that were already there when this one was issued.
    other_live_codes: int = 0
    revoked_tokens: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RedeemedCode:
    campaign_id: str
    session_id: str
    seat: str


def generate_code() -> str:
    """A uniformly random 4-digit code from the operating system's CSPRNG."""
    return f"{secrets.randbelow(CODE_SPACE):0{CODE_DIGITS}d}"


def is_well_formed_code(code: str) -> bool:
    return len(code) == CODE_DIGITS and code.isascii() and code.isdigit()


def is_pair_seat(seat: str) -> bool:
    return PAIR_SEAT_RE.fullmatch(seat) is not None


def format_time(value: datetime) -> str:
    """ISO 8601 UTC with milliseconds and a ``Z`` suffix (the API's ``expires_at`` form)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def issue_code(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    session_id: str,
    seat: str,
    now: datetime,
    generate: CodeSource | None = None,
) -> IssuedCode:
    """Store and return a fresh code for ``seat`` of the session.

    In one transaction: drop dead rows (used or expired), drop this seat's earlier unused code,
    then draw (``generate``, default :func:`generate_code`) until the code is not held by any
    remaining (live) row.
    """
    draw = generate if generate is not None else generate_code
    if not is_pair_seat(seat):
        raise ValueError(f"not a seat a code can be issued for: {seat!r}")
    created = format_time(now)
    expires_at = now + CODE_TTL
    with conn:
        conn.execute(
            "DELETE FROM pairing_codes WHERE used_at IS NOT NULL OR expires_at <= ?", (created,)
        )
        conn.execute(
            "DELETE FROM pairing_codes WHERE campaign_id = ? AND session_id = ? AND seat = ?",
            (campaign_id, session_id, seat),
        )
        for _ in range(MAX_DRAWS):
            code = draw()
            if not is_well_formed_code(code):
                raise ValueError("the code source produced a malformed code")
            taken = conn.execute("SELECT 1 FROM pairing_codes WHERE code = ?", (code,)).fetchone()
            if taken is None:
                break
        else:
            raise CodeSpaceExhaustedError("no free pairing code")
        # Dead rows are gone, so every remaining row is a live code issued before this one.
        (others,) = conn.execute("SELECT COUNT(*) FROM pairing_codes").fetchone()
        conn.execute(
            "INSERT INTO pairing_codes "
            "(code, campaign_id, session_id, seat, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (code, campaign_id, session_id, seat, created, format_time(expires_at)),
        )
        revoked = conn.execute(
            "UPDATE auth_tokens SET revoked_at = ? WHERE campaign_id = ? AND session_id = ? "
            "AND seat = ? AND scope = 'child' AND revoked_at IS NULL RETURNING token_hash",
            (created, campaign_id, session_id, seat),
        ).fetchall()
    return IssuedCode(
        code=code,
        campaign_id=campaign_id,
        session_id=session_id,
        seat=seat,
        created_at=now,
        expires_at=expires_at,
        other_live_codes=int(others),
        revoked_tokens=tuple(row[0] for row in revoked),
    )


def redeem_code(
    conn: sqlite3.Connection,
    code: str,
    *,
    now: datetime,
    session_is_open: SessionOpenCheck,
) -> RedeemedCode | None:
    """Mark ``code`` used and return what it was for, or ``None`` when it is not live.

    Not live: malformed, unknown, already used, at or past its expiry, or for a session that is
    no longer open. The claim is one conditional ``UPDATE``: of two racing requests exactly one
    changes the row.
    """
    if not is_well_formed_code(code):
        return None
    row = conn.execute(
        "SELECT campaign_id, session_id, seat, expires_at, used_at FROM pairing_codes "
        "WHERE code = ?",
        (code,),
    ).fetchone()
    if row is None or row["used_at"] is not None:
        return None
    if now >= parse_time(row["expires_at"]):
        return None
    if not session_is_open(row["campaign_id"], row["session_id"]):
        return None
    with conn:
        cur = conn.execute(
            "UPDATE pairing_codes SET used_at = ? WHERE code = ? AND used_at IS NULL "
            "AND expires_at = ?",
            (format_time(now), code, row["expires_at"]),
        )
    if cur.rowcount != 1:
        return None
    return RedeemedCode(
        campaign_id=row["campaign_id"], session_id=row["session_id"], seat=row["seat"]
    )


def delete_session_codes(conn: sqlite3.Connection, campaign_id: str, session_id: str) -> int:
    """Drop every code of a session (it has ended); returns how many were dropped."""
    with conn:
        cur = conn.execute(
            "DELETE FROM pairing_codes WHERE campaign_id = ? AND session_id = ?",
            (campaign_id, session_id),
        )
    return cur.rowcount


def cancel_live_codes(conn: sqlite3.Connection) -> int:
    """Drop every unused code (repeated wrong codes); returns how many were dropped."""
    with conn:
        cur = conn.execute("DELETE FROM pairing_codes WHERE used_at IS NULL")
    return cur.rowcount


@dataclass(slots=True)
class IssueRound:
    """Filled in by the caller of :meth:`PairRateLimiter.issuing` with the issued code's
    :attr:`IssuedCode.other_live_codes`; left unset, other codes are assumed live."""

    other_live_codes: int | None = None


class PairRateLimiter:
    """Per-peer lockout, a global failure cap and code cancellation for ``POST /api/auth/pair``.

    The app holds one instance on ``app.state``; tests pass a controllable ``clock``.
    """

    def __init__(
        self,
        *,
        max_attempts: int = PAIR_MAX_ATTEMPTS,
        window_seconds: float = PAIR_WINDOW_SECONDS,
        lock_duration_seconds: float = PAIR_LOCK_SECONDS,
        global_max_failures: int = GLOBAL_MAX_FAILURES_PER_MINUTE,
        global_window_seconds: float = GLOBAL_WINDOW_SECONDS,
        cancel_after_failures: int = CANCEL_AFTER_FAILURES,
        cancel_window_seconds: float = CANCEL_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.peers = KeyedPinRateLimiter(
            max_attempts=max_attempts,
            window_seconds=window_seconds,
            lock_duration_seconds=lock_duration_seconds,
            clock=clock,
        )
        self._global_max = global_max_failures
        self._global_window = global_window_seconds
        self._clock = clock
        self.global_limiter = self._new_global_limiter()
        self._serial = threading.Lock()
        self._cancel_after = cancel_after_failures
        self._cancel_window = cancel_window_seconds
        self._failures: deque[float] = deque()
        self._codes_cancelled = False

    def _new_global_limiter(self) -> PinRateLimiter:
        # Reaching the cap locks pairing for everyone for one more window.
        return PinRateLimiter(
            max_attempts=self._global_max,
            window_seconds=self._global_window,
            lock_duration_seconds=self._global_window,
            clock=self._clock,
        )

    @property
    def codes_cancelled(self) -> bool:
        """Live codes were cancelled after repeated wrong codes; pairing waits for a new code."""
        return self._codes_cancelled

    def record_network_failure(self) -> bool:
        """Count a wrong code from any peer; ``True`` when it reaches the cancel threshold.

        Call only inside :meth:`attempt`. On ``True`` the caller cancels the live codes; pairing
        stays refused (:attr:`codes_cancelled`) until :meth:`issuing` runs.
        """
        now = self._clock()
        self._failures.append(now)
        while self._failures and now - self._failures[0] >= self._cancel_window:
            self._failures.popleft()
        if len(self._failures) < self._cancel_after:
            return False
        self._failures.clear()
        self._codes_cancelled = True
        return True

    @contextmanager
    def issuing(self) -> Iterator[IssueRound]:
        """Hold the pairing slot while the parent issues a code; on success, pairing reopens.

        Pairing works again as soon as the parent has handed out a new code (the cancellation
        flag and the per-minute network cap are reset). The cancellation count is reset only
        when the caller reports (:class:`IssueRound`) that no other code was live; otherwise it
        keeps counting until its window passes or the codes are cancelled.
        """
        with self._serial:
            issue_round = IssueRound()
            yield issue_round
            if issue_round.other_live_codes == 0:
                self._failures.clear()
            self._codes_cancelled = False
            self.global_limiter = self._new_global_limiter()

    @contextmanager
    def attempt(self, key: str) -> Iterator[tuple[PinRateLimiter, PinRateLimiter]]:
        """Hold the pairing slot for one check-lookup-record step; yields (peer, global).

        All pairing attempts run one at a time (a lookup is a fast indexed read), so neither the
        per-peer budget nor the global cap can be overrun by simultaneous requests.
        """
        with self._serial, self.peers.attempt(key) as peer:
            yield peer, self.global_limiter


__all__ = [
    "CANCEL_AFTER_FAILURES",
    "CANCEL_WINDOW_SECONDS",
    "CODE_DIGITS",
    "CODE_RE_PATTERN",
    "CODE_SPACE",
    "CODE_TTL",
    "GLOBAL_MAX_FAILURES_PER_MINUTE",
    "GLOBAL_WINDOW_SECONDS",
    "PAIR_LOCK_SECONDS",
    "PAIR_MAX_ATTEMPTS",
    "PAIR_SEAT_RE",
    "PAIR_WINDOW_SECONDS",
    "PARTY_SEAT",
    "CodeSpaceExhaustedError",
    "IssueRound",
    "IssuedCode",
    "PairRateLimiter",
    "RedeemedCode",
    "cancel_live_codes",
    "delete_session_codes",
    "format_time",
    "generate_code",
    "is_pair_seat",
    "is_well_formed_code",
    "issue_code",
    "parse_time",
    "redeem_code",
]
