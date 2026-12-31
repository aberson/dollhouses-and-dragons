"""The single writer: every append to a session's ``events.jsonl`` goes through here.

The engine holds one :class:`asyncio.Lock` per session (kept for the engine's lifetime, never
replaced) and assigns ``seq`` under it, so concurrent appends are gap-free and strictly
increasing. Code on other threads must hand work to the event loop
(``loop.call_soon_threadsafe``) rather than call :meth:`Engine.append` directly.

A failed or cancelled write never leaves the lock early: the writer waits for its worker thread
to finish, marks the session for a reload, and the next append re-reads the log's last good
state (repairing a partial line) under the same lock before it assigns a ``seq``.

Disk reads can block (``read_json`` retries while Windows refuses a read), so the async paths
never read on the event loop: loading or reloading a handle runs in a worker thread under the
session's lock (:meth:`Engine.load`, :meth:`Engine.append`), and request handlers that only read
use the thread-safe, read-only :meth:`Engine.current_session_snapshot` and
:meth:`Engine.peek_state` from the threadpool.

Every load or reload of a handle, from the async paths' worker threads or from the blocking
:meth:`Engine.open_session` family (startup recovery, tests), runs under one per-session
:class:`threading.Lock`, the load guard, and re-checks the cache inside it. So a session is
loaded, and its restart recovery written, exactly once however the calls overlap.

After each append the engine publishes a ``session.state`` signal ``{version}`` (the new
``seq``) for that session on the pub/sub hub, under the session lock so signals leave in ``seq``
order. When the event is ``session_ended`` it first cuts off the WebSocket subscribers bound to
that session (child devices), then, after the lock is released, runs the session-ended hooks
in a worker thread. Token and pairing-code revocation runs before the end event is appended.
A revocation failure stops the append. Post-end notification failures are logged.

:meth:`Engine.transact` is the writer's general form: a pure decision on the current state, made
under the session lock, returns the events to append (or refuses), so a check such as "the next
free seat" or "no other seat holds this character" cannot race another append. :meth:`Engine.append`
is the one-event case.

The writer checks each event's type against the one type list, a suggestion's kind against the
kind list, and an ``action_set_shown`` event's shape (2 to 4 text choices, at most one player
seat), whatever route or later suggestion approval produced it. :meth:`Engine.publish` sends the
small parent feeds (for example ``picks``) for a session.

``session_started`` and ``session_ended`` also update ``session.json`` (status, ``started_at``,
``ended_at``). On load, ``session.json`` is reconciled with the log; the log wins.

Loading a session repairs a truncated last line (see ``storage/eventlog.py``) and performs restart
recovery: every requested picture with no result gets ``image_failed`` with
``reason: "restart"``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from dnd.clock import Clock, utc_now_iso
from dnd.core.errors import (
    EventLogCorruptError,
    InvalidEventError,
    SessionAlreadyOpenError,
    SessionEndedError,
)
from dnd.core.pubsub import PubSub
from dnd.game.events import (
    MAX_ACTION_CHOICES,
    MIN_ACTION_CHOICES,
    SUGGESTION_KINDS,
    Event,
    is_event_type,
)
from dnd.game.state import STATUS_ENDED, GameState, apply, fold
from dnd.storage.atomic import read_json, write_json_atomic
from dnd.storage.campaigns import list_campaign_ids, read_campaign, returning_avatar
from dnd.storage.eventlog import (
    EventLogLoad,
    SkippedLine,
    append_event,
    read_event_log,
    repair_tail,
)
from dnd.storage.paths import (
    IMAGE_ID_RE,
    SEAT_RE,
    DataPaths,
    validate_campaign_id,
    validate_session_id,
)
from dnd.storage.sessions import (
    SessionOptions,
    create_session_files,
    find_open_sessions,
    list_session_ids,
    read_session,
    update_session_record,
)
from dnd.storage.shelf import save_picture
from dnd.ws.envelope import build_envelope
from dnd.ws.topics import Topic

log = logging.getLogger(__name__)

RESTART_REASON: Final = "restart"
_SUGGESTION_KIND_SET: Final = frozenset(SUGGESTION_KINDS)

SessionKey = tuple[str, str]
# Called with ``(campaign_id, session_id)`` in a worker thread after ``session_ended`` is written.
SessionEndedHook = Callable[[str, str], None]
# ``Engine.transact``'s decision: the current state in, the events to append out (or a refusal).
Decision = Callable[[GameState], Sequence[tuple[str, object]]]


@dataclass
class SessionHandle:
    campaign_id: str
    session_id: str
    state: GameState
    last_seq: int
    skipped: list[SkippedLine] = field(default_factory=list)
    recovered_jobs: list[str] = field(default_factory=list)
    # Set after a failed or cancelled write: the file may differ from ``state``/``last_seq``.
    needs_reload: bool = False

    @property
    def key(self) -> SessionKey:
        return (self.campaign_id, self.session_id)


def validate_event_input(event_type: object, data: object) -> dict[str, Any]:
    """Check an event's type against the one type list and its ``data`` top-level shape.

    Returns a JSON round-tripped copy of ``data`` so later caller mutation cannot change history.
    """
    if not is_event_type(event_type):
        raise InvalidEventError(f"unknown event type: {event_type!r}")
    if not isinstance(data, dict):
        raise InvalidEventError("event data must be an object")
    try:
        copied = json.loads(json.dumps(data, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise InvalidEventError(f"event data is not JSON-serialisable: {exc}") from exc
    if event_type == "suggestion_offered":
        suggestion = copied.get("suggestion")
        if not isinstance(suggestion, dict) or suggestion.get("kind") not in _SUGGESTION_KIND_SET:
            raise InvalidEventError("suggestion kind is not in the suggestion kind list")
    if event_type == "action_set_shown":
        _check_action_set(copied)
    assert isinstance(copied, dict)
    return copied


def _check_action_set(data: dict[str, Any]) -> None:
    """An action set has 2 to 4 non-empty text choices, a text prompt and at most one seat."""
    if "quick" in data and not isinstance(data["quick"], bool):
        raise InvalidEventError("quick must be a boolean")
    choices = data.get("choices")
    if (
        not isinstance(choices, list)
        or not MIN_ACTION_CHOICES <= len(choices) <= MAX_ACTION_CHOICES
        or not all(isinstance(c, str) and c for c in choices)
    ):
        raise InvalidEventError(
            f"an action set needs {MIN_ACTION_CHOICES} to {MAX_ACTION_CHOICES} text choices"
        )
    if not isinstance(data.get("prompt", ""), str):
        raise InvalidEventError("an action set's prompt must be text")
    for_seat = data.get("for_seat")
    if for_seat is not None and not (isinstance(for_seat, str) and SEAT_RE.fullmatch(for_seat)):
        raise InvalidEventError("an action set's for_seat must be a player seat")


def session_record_changes(before: GameState, after: GameState, event: Event) -> dict[str, Any]:
    """The ``session.json`` fields an event changes (empty for most events)."""
    changes: dict[str, Any] = {}
    if after.status != before.status:
        changes["status"] = after.status
    if event.type == "session_started" and "status" in changes:
        changes["started_at"] = event.ts
    if event.type == "session_ended" and "status" in changes:
        changes["ended_at"] = event.ts
    return changes


def lifecycle_from_log(events: Iterable[Event], state: GameState) -> dict[str, Any]:
    """``status``, ``started_at`` and ``ended_at`` as the event log says they are."""
    started_at: str | None = None
    ended_at: str | None = None
    current = GameState()
    for event in events:
        if event.type in ("session_started", "session_ended"):
            nxt = apply(current, event)
            changes = session_record_changes(current, nxt, event)
            started_at = changes.get("started_at", started_at)
            ended_at = changes.get("ended_at", ended_at)
            current = nxt
    return {"status": state.status, "started_at": started_at, "ended_at": ended_at}


async def _finish_in_thread[T](fn: Callable[..., T], *args: object) -> T:
    """Run ``fn`` in a worker thread and wait for it to finish even if cancelled meanwhile.

    The caller's lock is therefore never released while the thread may still touch the files.
    """
    task = asyncio.ensure_future(asyncio.to_thread(fn, *args))
    cancelled = False
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return task.result()


class Engine:
    def __init__(
        self, paths: DataPaths, clock: Clock = utc_now_iso, *, pubsub: PubSub | None = None
    ) -> None:
        self.paths = paths
        self.clock = clock
        self.pubsub = pubsub
        # Pairing and the final revoke/append must not interleave.
        self.pairing_lock = threading.Lock()
        self.revoke_session_tokens: SessionEndedHook | None = None
        self._session_ended_hooks: list[SessionEndedHook] = []
        self._handles: dict[SessionKey, SessionHandle] = {}
        self._locks: dict[SessionKey, asyncio.Lock] = {}
        # Serialises open-session transitions (creating a session) across all campaigns.
        self._session_lock = asyncio.Lock()
        # Per-session load guards (threading locks: loads run on worker threads too).
        self._load_guards: dict[SessionKey, threading.Lock] = {}
        self._load_guards_lock = threading.Lock()

    def _lock_for(self, key: SessionKey) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = self._locks[key] = asyncio.Lock()
        return lock

    def _load_guard(self, key: SessionKey) -> threading.Lock:
        with self._load_guards_lock:
            guard = self._load_guards.get(key)
            if guard is None:
                guard = self._load_guards[key] = threading.Lock()
            return guard

    # -- loading -------------------------------------------------------------------------------

    def _read_log(self, key: SessionKey) -> EventLogLoad:
        path = self.paths.events_file(*key)
        load = read_event_log(path)
        for skipped in load.skipped:
            log.warning(
                "skipped bad last line %d of %s/%s events.jsonl: %s",
                skipped.line_number,
                key[0],
                key[1],
                skipped.reason,
            )
        repair_tail(path, load)
        return load

    def _reconcile_record(self, key: SessionKey, load: EventLogLoad, state: GameState) -> None:
        if update_session_record(self.paths, *key, lifecycle_from_log(load.events, state)):
            log.warning("session.json of %s/%s did not match its event log; fixed", *key)
        self._restore_shelf(key, state)

    def _restore_shelf(self, key: SessionKey, state: GameState) -> None:
        for image, (title, created_at) in state.shelf_entries.items():
            if IMAGE_ID_RE.fullmatch(image):
                save_picture(self.paths, *key, image, title, created_at)

    def _load(self, key: SessionKey) -> SessionHandle:
        """First load of a session: repair, reconcile ``session.json``, restart recovery."""
        read_session(self.paths, *key)  # 404 for an unknown session
        load = self._read_log(key)
        state = fold(load.events)
        handle = SessionHandle(
            campaign_id=key[0],
            session_id=key[1],
            state=state,
            last_seq=load.last_seq,
            skipped=list(load.skipped),
        )
        self._reconcile_record(key, load, state)
        if state.status != STATUS_ENDED:
            if state.open_jobs:
                images = self.paths.images_dir(*key)
                keep = set(state.approved_images) | {p["image_id"] for p in state.pending_images}
                keep.update(p["avatar_image_id"] for p in state.players if p["avatar_image_id"])
                if state.main_image_id:
                    keep.add(state.main_image_id)
                for path in images.glob("img-*.jpg"):
                    if IMAGE_ID_RE.fullmatch(path.name) and path.name not in keep:
                        path.unlink(missing_ok=True)
            for job_id in list(state.open_jobs):
                data = validate_event_input(
                    "image_failed", {"job_id": job_id, "reason": RESTART_REASON}
                )
                event, new_state, changes = self._prepare(handle, "image_failed", data)
                self._persist(key, event, changes, new_state)
                self._commit(handle, event, new_state)
                handle.recovered_jobs.append(job_id)
        keep_refs = set(handle.state.avatar_references.values())
        for ref in self.paths.session_dir(*key).glob("avatar-ref-*.jpg"):
            if (
                re.fullmatch(r"avatar-ref-[0-9a-f]{32}\.jpg", ref.name)
                and ref.name not in keep_refs
            ):
                ref.unlink(missing_ok=True)
        self._handles[key] = handle
        return handle

    def _reload(self, handle: SessionHandle) -> None:
        """Re-read the log after a failed write. No restart recovery: jobs may still be running.

        Only call while holding the session lock, or when it is free (no write in flight).
        """
        load = self._read_log(handle.key)
        handle.state = fold(load.events)
        handle.last_seq = load.last_seq
        handle.skipped = list(load.skipped)
        self._reconcile_record(handle.key, load, handle.state)
        handle.needs_reload = False

    def _current_handle(self, key: SessionKey) -> SessionHandle:
        """The handle, loaded or refreshed, under the session's load guard (blocking I/O).

        The cache is re-checked inside the guard, so overlapping callers share one load.
        """
        with self._load_guard(key):
            handle = self._handles.get(key)
            if handle is None:
                return self._load(key)
            if handle.needs_reload:
                self._reload(handle)
            return handle

    def open_session(self, campaign_id: str, session_id: str) -> SessionHandle:
        """Return the in-memory handle, loading (and repairing, recovering) it on first use.

        For startup recovery only (:meth:`recover_open_sessions`, before the server takes
        requests; tests call it the same way). It blocks and may write files, so no request
        handler calls it: request handlers read through :meth:`peek_state` and
        :meth:`current_session_snapshot`, and async code uses :meth:`load` and :meth:`append`.
        Even so it is safe to overlap with them: the load goes through the session's load guard,
        so it never runs twice, and a handle waiting for a reload is refreshed here only while no
        append holds its lock.
        """
        key = (validate_campaign_id(campaign_id), validate_session_id(session_id))
        handle = self._handles.get(key)
        if handle is not None and handle.needs_reload and self._lock_for(key).locked():
            return handle
        return self._current_handle(key)

    def rebuild_state(self, campaign_id: str, session_id: str) -> GameState:
        """Fold the events file from scratch (read only; no repair, no recovery)."""
        path = self.paths.events_file(campaign_id, session_id)
        return fold(read_event_log(path).events)

    def state(self, campaign_id: str, session_id: str) -> GameState:
        """Blocking, like :meth:`open_session`."""
        return self.open_session(campaign_id, session_id).state

    async def load(self, campaign_id: str, session_id: str) -> SessionHandle:
        """Async :meth:`open_session`: any disk work runs in a worker thread, under the lock."""
        key = (validate_campaign_id(campaign_id), validate_session_id(session_id))
        async with self._lock_for(key):
            handle = self._handles.get(key)
            if handle is not None and not handle.needs_reload:
                return handle
            return await _finish_in_thread(self._current_handle, key)

    # -- read-only views, safe on any thread ---------------------------------------------------

    def peek_state(self, campaign_id: str, session_id: str) -> GameState:
        """The loaded state, or a read-only fold of the log (never loads, repairs or recovers)."""
        handle = self._handles.get((campaign_id, session_id))
        if handle is not None and not handle.needs_reload:
            return handle.state
        return self.rebuild_state(campaign_id, session_id)

    def open_sessions_snapshot(self) -> list[SessionKey]:
        """Read-only :meth:`open_sessions` (the log still wins over ``session.json``)."""
        return [
            key
            for key in find_open_sessions(self.paths)
            if self.peek_state(*key).status != STATUS_ENDED
        ]

    def current_session_snapshot(self) -> SessionKey | None:
        open_sessions = self.open_sessions_snapshot()
        return open_sessions[0] if open_sessions else None

    def forget(self, campaign_id: str, session_id: str) -> None:
        """Drop the cached handle so the next access loads from disk as after a restart.

        The session's lock is kept. Call only while no append to that session is in flight.
        """
        self._handles.pop((campaign_id, session_id), None)

    # -- writing -------------------------------------------------------------------------------

    def _prepare(
        self, handle: SessionHandle, event_type: str, clean: dict[str, Any]
    ) -> tuple[Event, GameState, dict[str, Any]]:
        """Build the next event (already validated) and the state after it; nothing is written."""
        if handle.state.status == STATUS_ENDED:
            raise SessionEndedError("the session has ended")
        event = Event(seq=handle.last_seq + 1, ts=self.clock(), type=event_type, data=clean)
        new_state = apply(handle.state, event)
        return event, new_state, session_record_changes(handle.state, new_state, event)

    def _persist(
        self, key: SessionKey, event: Event, changes: dict[str, Any], new_state: GameState
    ) -> None:
        """Write the event line, then the ``session.json`` fields it changes (blocking I/O)."""
        if event.type == "session_ended":
            with self.pairing_lock:
                if self.revoke_session_tokens is not None:
                    self.revoke_session_tokens(*key)
                append_event(self.paths.events_file(*key), event)
                update_session_record(self.paths, *key, changes)
            return
        append_event(self.paths.events_file(*key), event)
        if event.type == "image_approved":
            image = event.data.get("image_id", "")
            entry = new_state.shelf_entries.get(image)
            if entry and IMAGE_ID_RE.fullmatch(image):
                save_picture(self.paths, *key, image, *entry)
        if event.type == "avatar_approved":
            player = next(
                (
                    p
                    for p in self._handles[key].state.players
                    if p["seat"] == event.data.get("seat")
                ),
                None,
            )
            if player and player["character_id"] == event.data.get("character_id"):
                character = player["character_id"]
                source = self.paths.image_file(*key, event.data["image_id"])
                if source.is_file():
                    avatar = self.paths.character_avatar(key[0], character)
                    staging = avatar.with_suffix(".jpg.tmp")
                    staging.write_bytes(source.read_bytes())
                    staging.replace(avatar)
                    record = self.paths.character_file(key[0], character)
                    saved = read_json(record) if record.exists() else {}
                    saved.update(name=player["name"], character_id=character, avatar=avatar.name)
                    write_json_atomic(record, saved)
        if changes:
            update_session_record(self.paths, *key, changes)

    @staticmethod
    def _commit(handle: SessionHandle, event: Event, new_state: GameState) -> None:
        handle.state = new_state
        handle.last_seq = event.seq

    def add_session_ended_hook(self, hook: SessionEndedHook) -> None:
        """Run ``hook(campaign_id, session_id)`` (blocking, in a worker thread) after an end."""
        self._session_ended_hooks.append(hook)

    def remove_session_ended_hook(self, hook: SessionEndedHook) -> None:
        if hook in self._session_ended_hooks:
            self._session_ended_hooks.remove(hook)

    def _signal(self, key: SessionKey, event: Event) -> None:
        """Publish the change signal for an appended event (on the loop; never blocks)."""
        if self.pubsub is None:
            return
        if event.type == "session_ended":
            # Child devices of this session stop receiving before the last signal goes out.
            self.pubsub.revoke_session(key)
        envelope = build_envelope(Topic.session_state, {"version": event.seq})
        self.pubsub.publish(envelope, session=key)

    def publish(
        self, campaign_id: str, session_id: str, topic: Topic, payload: dict[str, Any]
    ) -> None:
        """Publish a small feed message about a session (on the loop; never blocks).

        The topic's scopes decide who may receive it (``ws/topics.py``); ``session.state``
        signals are sent by the writer itself and never through here.
        """
        if self.pubsub is None:
            return
        self.pubsub.publish(build_envelope(topic, payload), session=(campaign_id, session_id))

    async def recover_end_notifications(self, key: SessionKey) -> None:
        """Finish live cleanup after recovery found a durable end event."""
        if self.pubsub is not None:
            self.pubsub.revoke_session(key)
        await self._run_session_ended_hooks(key)

    async def _run_session_ended_hooks(self, key: SessionKey) -> None:
        for hook in list(self._session_ended_hooks):
            try:
                await asyncio.to_thread(hook, *key)
            except Exception:
                log.exception("session-ended hook failed for %s/%s", *key)

    async def _write_locked(
        self, handle: SessionHandle, event_type: str, clean: dict[str, Any]
    ) -> Event:
        """Write one validated event, commit and signal it. The caller holds the session lock."""
        key = handle.key
        event, new_state, changes = self._prepare(handle, event_type, clean)
        write = asyncio.ensure_future(
            asyncio.to_thread(self._persist, key, event, changes, new_state)
        )
        cancelled = False
        # Never release the lock while the worker thread may still be writing.
        while not write.done():
            try:
                await asyncio.wait({write})
            except asyncio.CancelledError:
                cancelled = True
        error = None if write.cancelled() else write.exception()
        if error is not None or cancelled or write.cancelled():
            handle.needs_reload = True
            if error is not None:
                raise error
            raise asyncio.CancelledError
        expired = set(handle.state.avatar_references.values()) - set(
            new_state.avatar_references.values()
        )
        self._commit(handle, event, new_state)
        for name in expired:
            await asyncio.to_thread(self.paths.avatar_reference(*key, name).unlink, missing_ok=True)
        self._signal(key, event)
        return event

    async def append(
        self, campaign_id: str, session_id: str, event_type: str, data: object
    ) -> Event:
        """Validate, assign the next ``seq`` under the session lock, write one line, fold it."""
        clean = validate_event_input(event_type, data)
        events = await self.transact(campaign_id, session_id, lambda _state: [(event_type, clean)])
        return events[0]

    async def transact(
        self,
        campaign_id: str,
        session_id: str,
        decide: Decision,
        *,
        prepare_end: Callable[[GameState], None] | None = None,
        after_append: Callable[[Event], None] | None = None,
    ) -> list[Event]:
        """Decide on the current state and append the decided events, all under the session lock.

        ``decide(state)`` is pure (no I/O, no awaiting): it returns the events to append, as
        ``(type, data)`` pairs in order, or raises an :class:`AppError` to refuse. Nothing is
        written when it refuses, and no other append can change the state between the decision
        and the writes (so, for example, two players added at once get different seats). A
        repeat End returns no events. Other writes to an ended session are refused.
        End preparation runs under this same lock. Each event is written, folded and
        signalled in turn. The optional callback runs for each durable planned event, so its
        background work can start even if a later append fails.
        """
        key = (validate_campaign_id(campaign_id), validate_session_id(session_id))
        async with self._lock_for(key):
            handle = self._handles.get(key)
            if handle is None or handle.needs_reload:
                handle = await _finish_in_thread(self._current_handle, key)
            if handle.state.status == STATUS_ENDED:
                if prepare_end is not None:
                    return []
                raise SessionEndedError("the session has ended")
            planned = [
                (event_type, validate_event_input(event_type, data))
                for event_type, data in decide(handle.state)
            ]
            if not planned:
                raise InvalidEventError("nothing to append")
            if prepare_end is not None:
                await _finish_in_thread(prepare_end, handle.state)
            events = []
            for event_type, clean in planned:
                event = await self._write_locked(handle, event_type, clean)
                events.append(event)
                if after_append is not None:
                    after_append(event)
                if event_type == "character_set" and clean.get("character_id"):
                    player = next(
                        (p for p in handle.state.players if p["seat"] == clean.get("seat")), None
                    )
                    if player and not player["avatar_image_id"]:
                        image = await _finish_in_thread(
                            returning_avatar, self.paths, key, clean["character_id"]
                        )
                        if image:
                            approval = {
                                "character_id": clean["character_id"],
                                "seat": clean["seat"],
                                "image_id": image,
                            }
                            events.append(
                                await self._write_locked(handle, "avatar_approved", approval)
                            )
        if any(event.type == "session_ended" for event in events):
            await self._run_session_ended_hooks(key)
        return events

    # -- sessions ------------------------------------------------------------------------------

    def open_sessions(self) -> list[SessionKey]:
        """Sessions not ended, checked against their event logs (loading them if needed).

        Blocking, like :meth:`open_session`; request handlers use :meth:`open_sessions_snapshot`.
        """
        return [
            key
            for key in find_open_sessions(self.paths)
            if self.open_session(*key).state.status != STATUS_ENDED
        ]

    async def create_session(
        self,
        campaign_id: str,
        name: object,
        options: SessionOptions,
        finish_summary: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Create the next session of a campaign; refused while any session is open."""
        validate_campaign_id(campaign_id)
        async with self._session_lock:
            # 404 before 409 for an unknown campaign.
            await asyncio.to_thread(read_campaign, self.paths, campaign_id)
            open_now = await asyncio.to_thread(self.open_sessions_snapshot)
            if open_now:
                cid, sid = open_now[0]
                raise SessionAlreadyOpenError(f"session {sid} of campaign {cid} is still open")
            if finish_summary is not None:
                await _finish_in_thread(finish_summary, campaign_id)
            record = await asyncio.to_thread(
                create_session_files, self.paths, campaign_id, name, options, self.clock()
            )
            await self.load(campaign_id, record["id"])
            return record

    def current_session(self) -> SessionKey | None:
        """Blocking, like :meth:`open_session`; see :meth:`current_session_snapshot`."""
        open_sessions = self.open_sessions()
        return open_sessions[0] if open_sessions else None

    def recover_open_sessions(self) -> list[SessionKey]:
        """Recover open sessions and add approved pictures from earlier closed sessions."""
        opened = self.open_sessions()
        for cid in list_campaign_ids(self.paths):
            for sid in list_session_ids(self.paths, cid):
                key = (cid, sid)
                if key not in opened:
                    try:
                        self._restore_shelf(key, self.rebuild_state(*key))
                    except EventLogCorruptError:
                        log.warning("could not restore shelf pictures from %s/%s", *key)
        return opened
