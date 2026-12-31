"""In-process pub/sub for the WebSocket fan-out.

Adapted from the toybox project (MIT), same author.

A single uvicorn worker is a project invariant, so the broadcast hub lives in process memory.
Publishers (the engine after each append) call :meth:`PubSub.publish` on the event loop; it never
blocks and never awaits. Each subscriber owns a bounded :class:`asyncio.Queue`; when it is full the
OLDEST message is dropped (and counted in ``SubscriberState.dropped``), so a slow or dead
subscriber cannot hold up an append or any other subscriber. Every v0 topic is a "re-fetch your
view" signal or a feed whose latest message matters most, so dropping the oldest loses nothing
the client cannot recover by re-fetching.

Changes from toybox: toybox's ``system`` topic and its synthetic back-pressure notice are gone
(the topic list is plan section 6's, ``ws/topics.py``), and so is the coalescing of one toybox
topic. New here: a subscriber may be bound to one session (a child token's session); it then
receives only envelopes published for that session, and :meth:`PubSub.revoke_session` cuts it off
when that session ends. A subscriber starts with no topics: nothing is delivered until the
client's ``subscribe`` message picks them.

Not thread-safe: call every method from the event loop thread, except
:meth:`PubSub.publish_threadsafe`, the one entry for producers on other threads (worker threads,
the audio thread, a sync route in the threadpool). It hands the publish to the loop bound with
:meth:`PubSub.bind_loop` (the app binds its loop at startup).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

from dnd.ws.envelope import Envelope, build_envelope
from dnd.ws.topics import Topic

_logger = logging.getLogger(__name__)

DEFAULT_QUEUE_CAP: Final = 32

# ``(campaign_id, session_id)``, the same key the engine uses.
SessionKey = tuple[str, str]


@dataclass(slots=True)
class SubscriberState:
    """Per-subscriber state owned by :class:`PubSub`.

    ``session`` is ``None`` for a subscriber that sees every session (a parent) or the one
    session it is bound to (a child). ``revoked`` is set when that session ends; the WebSocket
    server waits on it and closes the connection.
    """

    queue: asyncio.Queue[Envelope]
    topics: set[Topic]
    session: SessionKey | None = None
    revoked: asyncio.Event = field(default_factory=asyncio.Event)
    seat: str | None = None
    token_hash: str | None = None
    dropped: int = 0
    closed: bool = False


class Subscriber:
    """Handle returned by :meth:`PubSub.subscribe`.

    Consumers call :meth:`get` to receive envelopes one at a time and :meth:`close` to detach
    from the hub.
    """

    def __init__(self, hub: PubSub, state: SubscriberState) -> None:
        self._hub = hub
        self._state = state

    @property
    def topics(self) -> frozenset[Topic]:
        return frozenset(self._state.topics)

    def set_topics(self, topics: Iterable[Topic]) -> None:
        """Replace the topic set (the caller has already applied the scope's permissions)."""
        self._state.topics = set(topics)

    @property
    def revoked(self) -> bool:
        return self._state.revoked.is_set()

    async def wait_revoked(self) -> None:
        await self._state.revoked.wait()

    async def get(self) -> Envelope:
        """Await the next envelope addressed to this subscriber."""
        return await self._state.queue.get()

    def get_nowait(self) -> Envelope:
        """Non-blocking variant of :meth:`get` (used by tests)."""
        return self._state.queue.get_nowait()

    def qsize(self) -> int:
        return self._state.queue.qsize()

    def seen(self, seat: str | None, timestamp: str) -> None:
        self._hub.seen(self._state, seat, timestamp)

    def close(self) -> None:
        self._hub.unsubscribe(self)

    @property
    def state(self) -> SubscriberState:
        return self._state


class PubSub:
    """Per-process broadcast hub.

    Intentionally tiny: a list of subscribers and a method that fans envelopes out to those whose
    topic set (and session binding) matches. Back-pressure is the per-subscriber queue's
    drop-oldest policy.
    """

    def __init__(self, *, max_per_subscriber: int = DEFAULT_QUEUE_CAP) -> None:
        if max_per_subscriber < 1:
            raise ValueError("max_per_subscriber must be >= 1")
        self._max = max_per_subscriber
        self._subs: list[SubscriberState] = []
        self._last_seen: dict[SessionKey, dict[str, str]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop | None) -> None:
        """The event loop :meth:`publish_threadsafe` hands publishes to (``None`` unbinds)."""
        self._loop = loop

    def subscribe(
        self, topics: Iterable[Topic] = (), *, session: SessionKey | None = None
    ) -> Subscriber:
        """Register a subscriber (with no topics unless given) and return its handle."""
        state = SubscriberState(
            queue=asyncio.Queue(maxsize=self._max), topics=set(topics), session=session
        )
        self._subs.append(state)
        return Subscriber(self, state)

    def seen(self, state: SubscriberState, seat: str | None, timestamp: str) -> None:
        if state.session is None or seat is None or state.revoked.is_set():
            return
        self._last_seen.setdefault(state.session, {})[seat] = timestamp
        if state.seat is None:
            state.seat = seat
            self.publish(build_envelope(Topic.session_state, {"devices_changed": True}))

    def devices(
        self, session: SessionKey, seats: Iterable[str], paired: Iterable[str]
    ) -> dict[str, dict[str, object]]:
        connected = {s.seat for s in self._subs if s.session == session and not s.revoked.is_set()}
        seen = self._last_seen.get(session, {})
        return {
            seat: {
                "paired": seat in paired,
                "connected": seat in connected,
                "last_seen": seen.get(seat),
            }
            for seat in seats
        }

    def unsubscribe(self, sub: Subscriber) -> None:
        state = sub.state
        if state.closed:
            return
        state.closed = True
        with contextlib.suppress(ValueError):
            self._subs.remove(state)
        if state.seat is not None and not state.revoked.is_set():
            self.publish(build_envelope(Topic.session_state, {"devices_changed": True}))

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    def publish(self, envelope: Envelope, *, session: SessionKey | None = None) -> None:
        """Fan ``envelope`` out to every interested subscriber. Never blocks.

        ``session`` names the session the envelope is about. A subscriber bound to a session
        receives only envelopes published for exactly that session; an unbound subscriber
        receives all of them. A full queue drops its oldest envelope.

        Must run on the event loop thread (the queues are :class:`asyncio.Queue`); a producer on
        any other thread calls :meth:`publish_threadsafe` instead.
        """
        for state in list(self._subs):
            if state.closed or state.revoked.is_set():
                continue
            if envelope.topic not in state.topics:
                continue
            if state.session is not None and state.session != session:
                continue
            self._enqueue(state, envelope)

    def publish_threadsafe(self, envelope: Envelope, *, session: SessionKey | None = None) -> bool:
        """Publish from any thread: schedules :meth:`publish` on the bound loop. Never blocks.

        Returns ``False`` (and logs) when no running loop is bound, so a producer off the loop
        never fails because the server is starting or stopping; the message is dropped then.
        """
        loop = self._loop
        if loop is None or loop.is_closed():
            _logger.warning("pubsub: no event loop bound; %s message dropped", envelope.topic.value)
            return False
        try:
            loop.call_soon_threadsafe(functools.partial(self.publish, envelope, session=session))
        except RuntimeError:
            # The loop closed between the check and the call.
            _logger.warning("pubsub: event loop closed; %s message dropped", envelope.topic.value)
            return False
        return True

    def revoke_tokens(self, digests: tuple[str, ...]) -> None:
        for state in self._subs:
            if state.token_hash in digests:
                state.revoked.set()

    def revoke_session(self, session: SessionKey) -> int:
        """Cut off every subscriber bound to ``session``; returns how many were cut off."""
        self._last_seen.pop(session, None)
        count = 0
        for state in list(self._subs):
            if state.session == session and not state.revoked.is_set():
                state.revoked.set()
                count += 1
        return count

    def _enqueue(self, state: SubscriberState, envelope: Envelope) -> None:
        try:
            state.queue.put_nowait(envelope)
            return
        except asyncio.QueueFull:
            pass
        # Drop the oldest, then enqueue. Single-threaded on the loop, so the slot just freed is
        # still free.
        try:
            state.queue.get_nowait()
            state.dropped += 1
        except asyncio.QueueEmpty:
            pass
        try:
            state.queue.put_nowait(envelope)
        except asyncio.QueueFull:
            _logger.error("pubsub queue still full after drop-oldest; envelope discarded")


__all__ = [
    "DEFAULT_QUEUE_CAP",
    "PubSub",
    "SessionKey",
    "Subscriber",
    "SubscriberState",
]
