"""Parent PIN hashing and storage backed by argon2id.

Adapted from the toybox project (MIT), same author.

The hash parameters are pinned at ``m=65536, t=3, p=4``. Each hash or verify allocates about
64 MiB, so at most :data:`MAX_CONCURRENT_ARGON2` of them run at once across the process; the rest
wait their turn (an unauthenticated burst of logins cannot exhaust memory).

The hash is persisted as a single row in the ``settings`` table under the key
:data:`PIN_HASH_SETTING_KEY`.

The PIN itself is ASCII digits only, 4-12 characters long. Failed verification at the API layer
logs a WARNING with the failure count only - never the attempted PIN or the stored hash. This
module is responsible only for hash and verify; the rate-limit state lives in
:mod:`dnd.core.pin_rate_limit`.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from typing import Final

from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

# argon2id parameters pinned by the spec. Kept as module constants so the unit test can assert
# the resulting hash string contains them.
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST = 65536  # KiB
ARGON2_PARALLELISM = 4

# PIN format. The frontend mirrors these two values (parent/components/pinForm.ts); a test checks
# that they match.
PIN_MIN_LENGTH = 4
PIN_MAX_LENGTH = 12

PIN_HASH_SETTING_KEY = "parent_pin_hash"

# ASCII-only digit class. Python's ``\d`` matches every Unicode digit category (Arabic-Indic,
# full-width, Devanagari...). A parent who set one of those could not re-enter it on a numeric
# keypad, so the stored PIN is kept inside the keypad-reproducible alphabet.
_DIGIT_RE = re.compile(r"^[0-9]+$")

# A single PasswordHasher instance is safe to share: it holds no per-call state.
_HASHER = PasswordHasher(
    time_cost=ARGON2_TIME_COST,
    memory_cost=ARGON2_MEMORY_COST,
    parallelism=ARGON2_PARALLELISM,
)

# Process-wide bound on simultaneous argon2 computations (each holds ARGON2_MEMORY_COST KiB).
MAX_CONCURRENT_ARGON2: Final = 2
_ARGON2_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_ARGON2)


class PinFormatError(ValueError):
    """Raised when a candidate PIN fails the digits-only / length check."""


def validate_pin_format(pin: str, *, max_length: int = PIN_MAX_LENGTH) -> None:
    """Raise :class:`PinFormatError` if ``pin`` isn't 4-N ASCII digits."""
    if not isinstance(pin, str):
        raise PinFormatError("pin must be a string")
    if len(pin) < PIN_MIN_LENGTH:
        raise PinFormatError(f"pin must be at least {PIN_MIN_LENGTH} digits")
    if len(pin) > max_length:
        raise PinFormatError(f"pin must be at most {max_length} digits")
    # fullmatch, not match: ``$`` would accept a trailing newline ("1234\n").
    if not _DIGIT_RE.fullmatch(pin):
        raise PinFormatError("pin must contain only digits 0-9")


def hash_pin(pin: str) -> str:
    """Hash ``pin`` with argon2id and return the encoded ``$argon2id$...`` string."""
    validate_pin_format(pin)
    with _ARGON2_SLOTS:
        return _HASHER.hash(pin)


def verify_pin(pin: str, stored_hash: str) -> bool:
    """Return True iff ``pin`` matches ``stored_hash``.

    A mismatch returns ``False``; a malformed stored hash also returns ``False`` (a corrupt row
    fails closed rather than crashing the auth path).
    """
    with _ARGON2_SLOTS:
        try:
            return bool(_HASHER.verify(stored_hash, pin))
        except VerifyMismatchError:
            return False
        except (InvalidHashError, VerificationError):
            return False


def get_pin_hash(conn: sqlite3.Connection) -> str | None:
    """Return the stored PIN hash, or ``None`` if no PIN has been set."""
    row = conn.execute(
        "SELECT value FROM settings WHERE key = ?",
        (PIN_HASH_SETTING_KEY,),
    ).fetchone()
    if row is None:
        return None
    value = row["value"] if isinstance(row, sqlite3.Row) else row[0]
    if value is None or value == "":
        return None
    return str(value)


def set_pin_hash(conn: sqlite3.Connection, pin: str) -> str:
    """Hash ``pin`` and upsert it under :data:`PIN_HASH_SETTING_KEY`; returns the stored hash."""
    digest = hash_pin(pin)
    with conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (PIN_HASH_SETTING_KEY, digest),
        )
    return digest


def set_first_pin_hash(conn: sqlite3.Connection, pin: str) -> bool:
    """First-run setup: store the hash only if no PIN exists yet.

    Returns ``False`` (and stores nothing) when a PIN is already set, so two setup requests that
    race each other cannot both succeed. An empty stored value counts as "not set" and is
    replaced, matching :func:`get_pin_hash`.
    """
    digest = hash_pin(pin)
    with conn:
        cur = conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value WHERE settings.value = ''",
            (PIN_HASH_SETTING_KEY, digest),
        )
    return cur.rowcount > 0


def clear_pin_hash(conn: sqlite3.Connection) -> None:
    """Drop the stored hash (the documented forgotten-PIN path)."""
    with conn:
        conn.execute(
            "DELETE FROM settings WHERE key = ?",
            (PIN_HASH_SETTING_KEY,),
        )


def pin_is_set(conn: sqlite3.Connection) -> bool:
    """Return True iff a PIN hash is stored (used by the bind guard at startup)."""
    return get_pin_hash(conn) is not None


__all__ = [
    "ARGON2_MEMORY_COST",
    "ARGON2_PARALLELISM",
    "ARGON2_TIME_COST",
    "MAX_CONCURRENT_ARGON2",
    "PIN_HASH_SETTING_KEY",
    "PIN_MAX_LENGTH",
    "PIN_MIN_LENGTH",
    "PinFormatError",
    "clear_pin_hash",
    "get_pin_hash",
    "hash_pin",
    "pin_is_set",
    "set_first_pin_hash",
    "set_pin_hash",
    "validate_pin_format",
    "verify_pin",
]
