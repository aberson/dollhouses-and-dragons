"""In-memory rate-limit state for the parent PIN gate.

Adapted from the toybox project (MIT), same author. The state machine:

* Window: 5 wrong PIN attempts within 5 minutes triggers a lock.
* Lock duration: 15 minutes from the 5th failure.
* While locked, any attempt (even with the correct PIN) is rejected.
* On the first failure outside the window, the counter resets to 1.
* On a successful attempt, the counter resets to 0.
* On lock expiry, both the lock and the counter reset.
* Process restart resets all state (accepted for v0).

The state is kept per client by :class:`KeyedPinRateLimiter`, keyed by :func:`client_key` of the
connection's peer address (an IPv4 address, or the /64 prefix of an IPv6 address, so one device
cannot rotate through its IPv6 addresses for fresh budgets). The app owns one instance.

Concurrency: :meth:`KeyedPinRateLimiter.attempt` serializes one client's attempts, so the lock
check, the slow PIN verify and the failure record run as one step. A burst of simultaneous
wrong PINs from one client therefore runs at most ``max_attempts`` verifications per lockout.
"""

from __future__ import annotations

import ipaddress
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

# Window-based bucket parameters. The constants are exported so tests
# can assert the values without re-typing the magic numbers.
ATTEMPT_WINDOW_SECONDS = 300.0  # 5 minutes
LOCK_DURATION_SECONDS = 900.0  # 15 minutes
MAX_ATTEMPTS = 5
# Upper bound on per-client buckets kept in memory (see KeyedPinRateLimiter).
MAX_TRACKED_CLIENTS = 1024


@dataclass(frozen=True, slots=True)
class RateLimitStatus:
    """Snapshot of the rate-limit state after recording an attempt.

    ``locked`` is ``True`` once the failure count has reached
    :data:`MAX_ATTEMPTS` within :data:`ATTEMPT_WINDOW_SECONDS`.
    ``seconds_until_unlock`` is ``0.0`` when not locked.
    """

    attempts: int
    locked: bool
    seconds_until_unlock: float
    attempts_remaining: int


class PinRateLimiter:
    """Thread-safe sliding-window counter for failed PIN attempts.

    The window is "from the first failure in the current bucket"; once
    :data:`ATTEMPT_WINDOW_SECONDS` elapses without reaching the lock
    threshold, the counter resets on the next failure.
    """

    def __init__(
        self,
        *,
        max_attempts: int = MAX_ATTEMPTS,
        window_seconds: float = ATTEMPT_WINDOW_SECONDS,
        lock_duration_seconds: float = LOCK_DURATION_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._lock_duration_seconds = lock_duration_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._failure_count = 0
        # Wall-clock seconds at which the current failure window opened.
        # ``None`` means there are no failures in flight.
        self._window_started_at: float | None = None
        # Wall-clock seconds at which the current lock expires; ``None``
        # means not locked.
        self._locked_until: float | None = None

    # -- internal helpers ------------------------------------------------

    def _resolve_now(self, now: float | None) -> float:
        return now if now is not None else self._clock()

    def _drop_expired_lock(self, now: float) -> None:
        """If the lock has expired, clear both the lock and the window."""
        if self._locked_until is not None and now >= self._locked_until:
            self._locked_until = None
            self._failure_count = 0
            self._window_started_at = None

    def _drop_expired_window(self, now: float) -> None:
        """If the window has expired without locking, reset the counter."""
        if (
            self._window_started_at is not None
            and now - self._window_started_at > self._window_seconds
        ):
            self._failure_count = 0
            self._window_started_at = None

    def _build_status(self, now: float) -> RateLimitStatus:
        if self._locked_until is not None and now < self._locked_until:
            return RateLimitStatus(
                attempts=self._failure_count,
                locked=True,
                seconds_until_unlock=self._locked_until - now,
                attempts_remaining=0,
            )
        remaining = max(0, self._max_attempts - self._failure_count)
        return RateLimitStatus(
            attempts=self._failure_count,
            locked=False,
            seconds_until_unlock=0.0,
            attempts_remaining=remaining,
        )

    # -- public API ------------------------------------------------------

    def record_failed_attempt(self, now: float | None = None) -> RateLimitStatus:
        """Record a failed PIN attempt and return the resulting status.

        If the resulting count reaches :data:`MAX_ATTEMPTS`, the lock
        is engaged for :data:`LOCK_DURATION_SECONDS` and the returned
        status carries ``locked=True``.
        """
        ts = self._resolve_now(now)
        with self._lock:
            self._drop_expired_lock(ts)
            # Already locked? Don't increment further; surface the
            # remaining-lock window. This matches the "during lock,
            # all attempts return 423" invariant.
            if self._locked_until is not None and ts < self._locked_until:
                return self._build_status(ts)
            self._drop_expired_window(ts)
            if self._window_started_at is None:
                self._window_started_at = ts
                self._failure_count = 1
            else:
                self._failure_count += 1
            if self._failure_count >= self._max_attempts:
                self._locked_until = ts + self._lock_duration_seconds
            return self._build_status(ts)

    def record_successful_attempt(self, now: float | None = None) -> None:
        """Reset the failure counter (no-op if already zero)."""
        ts = self._resolve_now(now)
        with self._lock:
            # Honour an active lock — a "successful" attempt here means
            # the verify_pin call succeeded but the API layer should
            # have rejected at the lock check. Defensive: don't drop
            # the lock on a stray success.
            if self._locked_until is not None and ts < self._locked_until:
                return
            self._failure_count = 0
            self._window_started_at = None
            self._locked_until = None

    def is_locked(self, now: float | None = None) -> bool:
        """Return True iff the lock is currently engaged."""
        ts = self._resolve_now(now)
        with self._lock:
            self._drop_expired_lock(ts)
            return self._locked_until is not None and ts < self._locked_until

    def seconds_until_unlock(self, now: float | None = None) -> float:
        """Return seconds remaining on the lock, or ``0.0`` if not locked."""
        ts = self._resolve_now(now)
        with self._lock:
            self._drop_expired_lock(ts)
            if self._locked_until is None:
                return 0.0
            return max(0.0, self._locked_until - ts)

    def status(self, now: float | None = None) -> RateLimitStatus:
        """Return a non-mutating snapshot of the current state."""
        ts = self._resolve_now(now)
        with self._lock:
            self._drop_expired_lock(ts)
            self._drop_expired_window(ts)
            return self._build_status(ts)


def client_key(address: str) -> str:
    """The limiter key for a peer address.

    IPv4 (and IPv4-mapped IPv6) keys by the full address; other IPv6 keys by its /64 prefix,
    since one device can hold many addresses inside its /64. A non-IP value is used as is.
    """
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        prefix = (int(ip) >> 64) << 64  # drops the interface id (and any zone)
        return f"{ipaddress.IPv6Address(prefix)}/64"
    return str(ip)


@dataclass
class _Bucket:
    limiter: PinRateLimiter
    # Held for the whole check-verify-record step of one attempt by this client.
    serial: threading.Lock = field(default_factory=threading.Lock)
    # Requests holding or waiting for ``serial``; a bucket in use is never pruned.
    in_use: int = 0


class KeyedPinRateLimiter:
    """One :class:`PinRateLimiter` per client key.

    Each client has its own bucket, so wrong PINs typed on one device do not lock the parent out
    on another. The app holds one instance on ``app.state`` (so each app, and each test, starts
    clean). The number of buckets is capped: when it is exceeded, idle buckets (no failures in
    flight, not locked, not in use) are dropped first; a locked bucket is never dropped.
    """

    def __init__(
        self,
        *,
        max_attempts: int = MAX_ATTEMPTS,
        window_seconds: float = ATTEMPT_WINDOW_SECONDS,
        lock_duration_seconds: float = LOCK_DURATION_SECONDS,
        max_keys: int = MAX_TRACKED_CLIENTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._lock_duration_seconds = lock_duration_seconds
        self._max_keys = max_keys
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, _Bucket] = {}

    def _bucket(self, key: str) -> _Bucket:
        """The bucket for ``key``, created when needed. Caller holds ``self._lock``."""
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self._max_keys:
                self._prune()
            bucket = _Bucket(
                PinRateLimiter(
                    max_attempts=self._max_attempts,
                    window_seconds=self._window_seconds,
                    lock_duration_seconds=self._lock_duration_seconds,
                    clock=self._clock,
                )
            )
            self._buckets[key] = bucket
        return bucket

    def for_client(self, key: str) -> PinRateLimiter:
        """Return the limiter for ``key``, creating it when needed (no serialization)."""
        with self._lock:
            return self._bucket(key).limiter

    @contextmanager
    def attempt(self, key: str) -> Iterator[PinRateLimiter]:
        """Hold ``key``'s attempt slot for one check-verify-record step.

        Attempts by the same client run one at a time, so a lock engaged by one attempt is seen
        by the next before it verifies anything. Different clients do not wait for each other.
        """
        with self._lock:
            bucket = self._bucket(key)
            bucket.in_use += 1
        try:
            with bucket.serial:
                yield bucket.limiter
        finally:
            with self._lock:
                bucket.in_use -= 1

    def _prune(self) -> None:
        unused = {k: b for k, b in self._buckets.items() if b.in_use == 0}
        for key, bucket in unused.items():
            if bucket.limiter.status().attempts == 0:
                del self._buckets[key]
        # Still full (every bucket has failures in flight): drop unlocked buckets, oldest first,
        # never a locked one, so a flood of addresses cannot clear a lockout.
        for key, bucket in unused.items():
            if len(self._buckets) < self._max_keys:
                break
            if key in self._buckets and not bucket.limiter.is_locked():
                del self._buckets[key]

    def __len__(self) -> int:
        with self._lock:
            return len(self._buckets)


__all__ = [
    "ATTEMPT_WINDOW_SECONDS",
    "LOCK_DURATION_SECONDS",
    "MAX_ATTEMPTS",
    "MAX_TRACKED_CLIENTS",
    "KeyedPinRateLimiter",
    "PinRateLimiter",
    "RateLimitStatus",
    "client_key",
]
