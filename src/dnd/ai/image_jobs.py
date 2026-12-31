"""The background picture queue: two jobs at a time, results as pending pictures.

A parent request (``POST /api/sessions/{sid}/images/request``, also the "picture now" button)
calls :meth:`ImageJobQueue.request_scene`. Under the session's lock (:meth:`Engine.transact`) it
checks the session is playing and that fewer than :data:`dnd.config.MAX_OPEN_IMAGE_JOBS` jobs are
open (409 ``image_queue_full`` otherwise), builds the prompt (``ai/prompts.py``) and appends
``image_requested {job_id, purpose: "scene", prompt}``. The ``job_id`` is ``job-<seq>``, the seq
of that very event. The request returns at once; the job runs as an asyncio task.

At most :data:`dnd.config.IMAGE_JOB_CONCURRENCY` jobs run at once. Live pictures run before
waiting shelf jobs. Both groups keep request order. A worker creates a fresh job folder, calls
the provider, checks and stores the picture (:func:`dnd.storage.images.store_picture`), then
removes the job folder. The worker never touches the engine: it hands its result to the job's
coroutine on the event loop, which appends the result through the engine:

* ``image_ready {job_id, image_id}``, then ``images.pending`` is published;
* ``image_failed {job_id, reason}`` on any failure (provider failure, timeout, missing tool, a
  refused file, an unexpected error), then ``images.pending`` and a ``notices`` message
  (``source: "image"``) are published. Nothing is raised: play goes on.

A result whose picture is already pending or was approved earlier (the same content hash) is
appended as ``image_failed`` with reason ``duplicate`` and the existing file is left alone.

**Shutdown** (:meth:`ImageJobQueue.shutdown`, from the app's lifespan): every job's cancel flag is
set, which kills a running tool's whole process tree (``ai/proc.py``); waiting jobs end without
running. Each appends ``image_failed`` (``cancelled`` or ``shutdown``) while the loop still runs;
whatever cannot be appended is closed by restart recovery (``reason: "restart"``). Staging files
are removed by the store's own cleanup, job folders by the job's.

A result whose picture was rejected earlier in the session (the same content hash) is appended as
``image_failed`` with reason ``rejected`` and its file is deleted: the reject deletes that file,
so the picture is never offered again with no file behind it.

**Job folders** are named ``<job id>-<8 hex>`` and hold a marker file (``.dnd-image-job``, the
job id) written at creation, plus the fresh, empty ``run`` folder the provider works in.

**Startup** (:func:`startup_cleanup`): leftover job folders in the work folder (name pattern AND
marker; never a link or junction) and leftover staging files in each open session's ``images/``
folder are removed, so a crash never makes them accumulate. Anything else in the work folder is
left untouched, whatever ``DND_WORK_DIR`` points at.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import logging
import os
import re
import secrets
import stat
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from dnd.ai.codex_cli import REFERENCE_FILENAME
from dnd.ai.prompts import PICTURE_RULES, avatar_picture_prompt, scene_picture_prompt
from dnd.ai.providers import (
    REASON_CANCELLED,
    REASON_NO_PICTURE,
    REASON_TIMEOUT,
    REASON_TOOL_FAILED,
    REASON_TOOL_MISSING,
    ImageProvider,
    ImageProviderError,
)
from dnd.api.play import require_playing
from dnd.config import (
    AVATAR_IMAGE_EDGE,
    IMAGE_JOB_CONCURRENCY,
    IMAGE_JOB_SHUTDOWN_GRACE_S,
    LIVE_PICTURE_RESERVE,
    MAX_OPEN_IMAGE_JOBS,
    MAX_UNDECIDED_SHELF_PICTURES,
    PICTURE_TIMER_PERIOD_S,
    SCENE_IMAGE_MAX_EDGE,
)
from dnd.core.errors import AppError, ImageNotPendingError, ImageQueueFullError
from dnd.game.engine import Engine
from dnd.game.events import Event
from dnd.game.state import STATUS_ENDED, GameState
from dnd.settings import settings_values
from dnd.storage.images import (
    BadPictureError,
    delete_picture,
    denied_message,
    store_picture,
    sweep_staging,
)
from dnd.storage.paths import DataPaths, validate_job_id
from dnd.ws.topics import Topic, notice_payload

log = logging.getLogger(__name__)

PURPOSE_SCENE: Final = "scene"
# Reasons the queue itself gives (providers give theirs: see providers.py).
REASON_BAD_PICTURE: Final = "bad_picture"
REASON_DUPLICATE: Final = "duplicate"
REASON_REJECTED: Final = "rejected"
REASON_SHUTDOWN: Final = "shutdown"
REASON_ERROR: Final = "error"

_REASON_TEXT: Final = {
    REASON_TOOL_MISSING: "the picture tool is not installed or not found",
    REASON_TOOL_FAILED: "the picture tool reported a problem",
    REASON_TIMEOUT: "the picture tool took too long",
    REASON_CANCELLED: "the job was stopped",
    REASON_NO_PICTURE: "the picture tool made no picture",
    REASON_BAD_PICTURE: "the picture file could not be used",
    REASON_DUPLICATE: "the same picture is already here",
    REASON_REJECTED: "the same picture was turned down earlier",
    REASON_SHUTDOWN: "the server was stopping",
    REASON_ERROR: "something went wrong",
}

SessionKey = tuple[str, str]

# Job folders: ``<job id>-<8 hex>`` directly under the work folder, each holding a marker file
# with its job id and the provider's ``run`` folder. Startup cleanup removes only such folders.
JOB_MARKER_NAME: Final = ".dnd-image-job"
JOB_RUN_DIRNAME: Final = "run"
_JOB_DIR_RE: Final = re.compile(r"(job-[1-9][0-9]{0,9})-[0-9a-f]{8}")
_JOB_DIR_ATTEMPTS: Final = 20
_MARKER_MAX_BYTES: Final = 64


def failure_notice_text(reason: str) -> str:
    why = _REASON_TEXT.get(reason, reason)
    return f"A picture could not be made ({why}). Play goes on; press Picture now to try again."


def job_id_for(seq: int) -> str:
    return validate_job_id(f"job-{seq}")


# --- job folders ---------------------------------------------------------------------------------


def _unlink_entry(path: Path) -> None:
    try:
        os.unlink(path)
    except PermissionError:
        # A read-only file (or a directory link, which only rmdir removes).
        try:
            os.chmod(path, stat.S_IWRITE)
            os.unlink(path)
        except OSError:
            os.rmdir(path)
    except IsADirectoryError:
        os.rmdir(path)


def _remove_contents(folder: Path) -> None:
    with os.scandir(folder) as scan:
        entries = list(scan)
    for entry in sorted(entries, key=lambda item: item.name == JOB_MARKER_NAME):
        path = Path(entry.path)
        if entry.is_symlink() or path.is_junction():
            _unlink_entry(path)  # the link itself; never what it points to
        elif entry.is_dir(follow_symlinks=False):
            _remove_contents(path)
            os.rmdir(path)
        else:
            _unlink_entry(path)


def remove_job_dir(job_dir: Path, work_root: Path) -> None:
    """Remove a job folder and everything in it, each entry by its exact path.

    Refuses anything that is not a direct child folder of ``work_root``. Links inside are
    removed as links; their targets are never touched.
    """
    root = work_root.resolve()
    if job_dir.is_symlink() or job_dir.is_junction():
        raise ValueError(f"refusing to remove a linked job folder: {job_dir}")
    if job_dir.resolve().parent != root:
        raise ValueError(f"refusing to remove a folder outside the work folder: {job_dir}")
    if not job_dir.exists():
        return
    _remove_contents(job_dir)
    os.rmdir(job_dir)


def make_job_dir(work_root: Path, job_id: str) -> Path:
    """A uniquely named job folder ``<job id>-<8 hex>`` holding its marker file.

    The marker (:data:`JOB_MARKER_NAME`, holding the job id) is written before anything else, so
    :func:`startup_cleanup` can tell this app's job folders from anything else in the work
    folder. The provider works in the fresh, empty :data:`JOB_RUN_DIRNAME` folder inside it
    (:func:`job_run_dir`).
    """
    validate_job_id(job_id)
    work_root.mkdir(parents=True, exist_ok=True)
    for _ in range(_JOB_DIR_ATTEMPTS):
        job_dir = work_root / f"{job_id}-{secrets.token_hex(4)}"
        try:
            os.mkdir(job_dir)
        except FileExistsError:
            continue
        with (job_dir / JOB_MARKER_NAME).open("x", encoding="ascii") as marker:
            marker.write(job_id)
        os.mkdir(job_dir / JOB_RUN_DIRNAME)
        return job_dir
    raise OSError(f"could not make a fresh job folder for {job_id}")  # pragma: no cover


def job_run_dir(job_dir: Path) -> Path:
    """The fresh, empty folder inside a job folder where the provider makes its picture."""
    return job_dir / JOB_RUN_DIRNAME


def is_job_dir(entry: os.DirEntry[str]) -> bool:
    """Whether a work-folder entry is a job folder this app made (name pattern AND marker).

    Links and junctions never count, and the marker must be a plain file holding the job id
    that the folder's name starts with.
    """
    match = _JOB_DIR_RE.fullmatch(entry.name)
    if match is None:
        return False
    path = Path(entry.path)
    if entry.is_symlink() or path.is_junction() or not entry.is_dir(follow_symlinks=False):
        return False
    marker = path / JOB_MARKER_NAME
    try:
        info = marker.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MARKER_MAX_BYTES:
            return False
        if marker.is_junction():  # pragma: no cover - a junction is a folder, not S_ISREG
            return False
        text = marker.read_text(encoding="ascii", errors="replace")
    except OSError:
        return False
    return text == match.group(1)


def startup_cleanup(paths: DataPaths, work_root: Path, sessions: Iterable[SessionKey]) -> int:
    """Remove leftover job folders and staging files (blocking; before any job runs).

    Only folders :func:`is_job_dir` recognizes are removed (each entry by its exact path, links
    as links). Anything else in the work folder is left untouched and reported in one log line,
    whatever ``DND_WORK_DIR`` points at.
    """
    removed = 0
    skipped: list[str] = []
    if work_root.is_dir() and not work_root.is_symlink() and not work_root.is_junction():
        with os.scandir(work_root) as scan:
            entries = list(scan)
        for entry in entries:
            if not is_job_dir(entry):
                skipped.append(entry.name)
                continue
            try:
                remove_job_dir(Path(entry.path), work_root)
                removed += 1
            except (OSError, ValueError) as exc:
                log.warning("could not remove leftover job folder %s: %s", entry.path, exc)
    if skipped:
        shown = ", ".join(sorted(skipped)[:5]) + (" ..." if len(skipped) > 5 else "")
        log.info(
            "left %d entr%s in the picture work folder %s alone (not job folders): %s",
            len(skipped),
            "y" if len(skipped) == 1 else "ies",
            work_root,
            shown,
        )
    for cid, sid in sessions:
        removed += sweep_staging(paths.images_dir(cid, sid))
    return removed


# --- the queue -----------------------------------------------------------------------------------


@dataclass
class _Job:
    campaign_id: str
    session_id: str
    job_id: str
    prompt: str
    shelf: bool = False
    avatar: bool = False
    reference: bytes | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    task: asyncio.Task[None] | None = None

    @property
    def key(self) -> SessionKey:
        return (self.campaign_id, self.session_id)


def _pending_ids(state: GameState) -> set[str]:
    return {p["image_id"] for p in state.pending_images}


class _SkipPicture(Exception):
    """No automatic request is due under the session lock."""


class ImageJobQueue:
    """See the module docstring. Every method runs on the event loop."""

    def __init__(
        self,
        engine: Engine,
        provider: ImageProvider,
        work_root: Path,
        *,
        concurrency: int = IMAGE_JOB_CONCURRENCY,
        max_open: int = MAX_OPEN_IMAGE_JOBS,
        max_edge: int = SCENE_IMAGE_MAX_EDGE,
        shutdown_grace_s: float = IMAGE_JOB_SHUTDOWN_GRACE_S,
    ) -> None:
        if concurrency < 1 or max_open < 1:
            raise ValueError("concurrency and max_open must be at least 1")
        self.engine = engine
        self.provider = provider
        self.work_root = work_root
        self.max_open = max_open
        self.max_edge = max_edge
        self.shutdown_grace_s = shutdown_grace_s
        self._concurrency = concurrency
        self._slot_loop: asyncio.AbstractEventLoop | None = None
        self._capacity = asyncio.Condition()
        self._running = 0
        self._waiting: list[_Job] = []
        self._jobs: dict[tuple[str, str, str], _Job] = {}
        self._stopping = False
        self.timer_clock: Callable[[], float] = time.monotonic
        self._timer_key: SessionKey | None = None
        self._last_tick = 0.0

    @contextlib.asynccontextmanager
    async def _slot(self, job: _Job) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        if self._slot_loop is not loop:
            self._capacity = asyncio.Condition()
            self._slot_loop = loop
        async with self._capacity:
            self._waiting.append(job)
            try:
                await self._capacity.wait_for(
                    lambda: (
                        self._running < self._concurrency
                        and min(self._waiting, key=lambda waiting: waiting.shelf) is job
                    )
                )
                self._running += 1
            finally:
                self._waiting.remove(job)
                self._capacity.notify_all()
        try:
            yield
        finally:
            async with self._capacity:
                self._running -= 1
                self._capacity.notify_all()

    @property
    def active_jobs(self) -> int:
        return len(self._jobs)

    # -- requests ----------------------------------------------------------------------------------

    @staticmethod
    def _disabled_rules(values: dict[str, Any]) -> frozenset[str]:
        return frozenset(key for key in PICTURE_RULES if not values[key])

    def _decide_request(
        self,
        state: GameState,
        seed: dict[str, Any] | None,
        values: dict[str, Any],
        origin: str = "parent",
        description: str = "",
    ) -> Sequence[tuple[str, object]]:
        require_playing(state)
        if len(state.open_jobs) >= self.max_open:
            raise ImageQueueFullError(
                f"{len(state.open_jobs)} pictures are already being made; wait for one to finish"
            )
        job_id = job_id_for(state.version + 1)
        prompt = scene_picture_prompt(
            state,
            seed,
            style=values["picture_style"],
            disabled_rules=self._disabled_rules(values),
            description=description,
        )
        data = {"job_id": job_id, "purpose": PURPOSE_SCENE, "prompt": prompt, "origin": origin}
        if description:
            data["description"] = description
        return [("image_requested", data)]

    async def request_avatar(
        self,
        campaign_id: str,
        session_id: str,
        seat: str,
        reference: bytes | None,
        *,
        redo: str | None = None,
    ) -> Event:
        key = campaign_id, session_id
        handle = await self.engine.load(*key)
        values, _ = await asyncio.to_thread(settings_values, self.engine.paths, None)
        original = handle.state.avatar_references.get(seat) if redo else None
        if original and reference is None:
            try:
                reference = await asyncio.to_thread(
                    self.engine.paths.avatar_reference(*key, original).read_bytes
                )
            except FileNotFoundError as exc:
                raise ImageNotPendingError("This avatar reference has already changed") from exc
        name = f"avatar-ref-{secrets.token_hex(16)}.jpg" if reference is not None else None

        def decide(state: GameState) -> Sequence[tuple[str, object]]:
            player = next((p for p in state.players if p["seat"] == seat), None)
            if not player or not player["name"]:
                raise AppError("Set a character first", code="character_required", status=409)
            if len(state.open_jobs) >= self.max_open:
                raise ImageQueueFullError("Wait for a picture to finish")
            if any(j["purpose"] == "avatar" and j["seat"] == seat for j in state.jobs.values()):
                raise AppError("This avatar is being made", code="avatar_in_progress", status=409)
            pending = [
                p["image_id"]
                for p in state.pending_images
                if p["purpose"] == "avatar" and p["seat"] == seat
            ]
            events: list[tuple[str, object]] = []
            if redo is not None:
                if redo not in pending or state.avatar_references.get(seat) != original:
                    raise ImageNotPendingError("This avatar has already changed")
                events.append(("image_rejected", {"image_id": redo}))
                pending.remove(redo)
            if pending:
                raise AppError("Decide the pending avatar first", code="avatar_pending", status=409)
            data = {
                "purpose": "avatar",
                "origin": "parent",
                "job_id": job_id_for(state.version + len(events) + 1),
                "seat": seat,
                "prompt": avatar_picture_prompt(
                    player["name"],
                    style=values["picture_style"],
                    disabled_rules=self._disabled_rules(values),
                ),
            }
            if name:
                data["reference"] = name
            events.append(("image_requested", data))
            return events

        if self._stopping:
            raise AppError("the server is stopping", code="server_stopping", status=503)
        path = self.engine.paths.avatar_reference(*key, name) if name else None
        try:
            if path is not None and reference is not None:
                await asyncio.to_thread(path.write_bytes, reference)
            events = await self.engine.transact(*key, decide)
        except AppError:
            if path:
                await asyncio.to_thread(path.unlink, missing_ok=True)
            raise
        result = self._start_job(*key, events[-1], reference)
        if redo:
            await self._delete_if_unreferenced(key, redo)
        return result

    async def request_shelf(self, cid: str, sid: str, titles: list[str]) -> list[str]:
        if self._stopping:
            raise AppError("the server is stopping", code="server_stopping", status=503)

        values, _ = await asyncio.to_thread(settings_values, self.engine.paths, None)

        def decide(state: GameState) -> Sequence[tuple[str, object]]:
            outstanding = sum(j["purpose"] == "shelf" for j in state.jobs.values())
            outstanding += sum(p["purpose"] == "shelf" for p in state.pending_images)
            if outstanding + len(titles) > MAX_UNDECIDED_SHELF_PICTURES:
                raise ImageQueueFullError(
                    "Approve or reject prepared pictures before requesting more"
                )
            if len(state.open_jobs) + len(titles) > self.max_open - LIVE_PICTURE_RESERVE:
                raise ImageQueueFullError("Wait for a picture to finish")
            return [
                (
                    "image_requested",
                    {
                        "purpose": "shelf",
                        "origin": "parent",
                        "title": title,
                        "prompt": scene_picture_prompt(
                            GameState(scene={"title": title, "detail": ""}),
                            style=values["picture_style"],
                            disabled_rules=self._disabled_rules(values),
                        ),
                        "job_id": job_id_for(state.version + offset),
                    },
                )
                for offset, title in enumerate(titles, 1)
            ]

        def launch(event: Event) -> None:
            self._start_job(cid, sid, event)

        events = await self.engine.transact(cid, sid, decide, after_append=launch)
        return [event.data["job_id"] for event in events]

    async def request_scene(
        self, campaign_id: str, session_id: str, description: str = ""
    ) -> Event:
        """Append ``image_requested`` for a scene picture and start its job in the background."""
        if self._stopping:
            raise AppError("the server is stopping", code="server_stopping", status=503)
        values, options = await asyncio.to_thread(
            settings_values, self.engine.paths, (campaign_id, session_id)
        )
        events = await self.engine.transact(
            campaign_id,
            session_id,
            lambda state: self._decide_request(
                state, options.get("seed"), values, description=description
            ),
        )
        return self._start_job(campaign_id, session_id, events[-1])

    def _start_job(
        self, campaign_id: str, session_id: str, event: Event, reference: bytes | None = None
    ) -> Event:
        job_id = event.data["job_id"]
        if job_id != job_id_for(event.seq):  # pragma: no cover - the writer assigns seq + 1
            log.error("job id %s does not match its event seq %d", job_id, event.seq)
        job = _Job(
            campaign_id,
            session_id,
            job_id,
            event.data["prompt"],
            avatar=event.data["purpose"] == "avatar",
            shelf=event.data["purpose"] == "shelf",
            reference=reference,
        )
        self._jobs[(campaign_id, session_id, job_id)] = job
        job.task = asyncio.create_task(self._run(job), name=f"image-{job_id}")
        return event

    # -- running -----------------------------------------------------------------------------------

    async def tick(self) -> None:
        key = await asyncio.to_thread(self.engine.current_session_snapshot)
        if key is None or (await self.engine.load(*key)).state.status != "playing":
            self._timer_key = None
            return
        now = self.timer_clock()
        if self._timer_key != key:
            self._timer_key, self._last_tick = key, now
            return
        values, options = await asyncio.to_thread(settings_values, self.engine.paths, key)
        if values["pictures_paused"] or now - self._last_tick < values["picture_interval_s"]:
            return
        self._last_tick = now

        def decide(state: GameState) -> Sequence[tuple[str, object]]:
            if (
                not state.scene["title"].strip()
                or state.encounter is not None
                or state.last_picture_subject == state.picture_subject()
                or any(job["purpose"] == "scene" for job in state.jobs.values())
                or len(state.open_jobs) >= self.max_open
            ):
                raise _SkipPicture
            return self._decide_request(state, options.get("seed"), values, "timer")

        try:
            events = await self.engine.transact(*key, decide)
        except _SkipPicture:
            return
        self._start_job(*key, events[-1])

    async def run_timer(self) -> None:
        while True:
            await asyncio.sleep(PICTURE_TIMER_PERIOD_S)
            try:
                await self.tick()
            except Exception:
                log.exception("picture timer could not check the current session")

    def _work(self, job: _Job) -> str:
        """Store one result. Retry once from the name only for an attached reference on
        tool failure or missing output. Timeout and cancellation end the job immediately.
        """
        images_dir = self.engine.paths.images_dir(job.campaign_id, job.session_id)
        job_dir = make_job_dir(self.work_root, job.job_id)
        run_dir = job_run_dir(job_dir)
        try:
            reference = run_dir / REFERENCE_FILENAME
            if job.reference is not None:
                reference.write_bytes(job.reference)
            try:
                produced = self.provider.generate(job.prompt, run_dir, job.cancel)
            except ImageProviderError as exc:
                if job.reference is None or exc.reason not in (
                    REASON_TOOL_FAILED,
                    REASON_NO_PICTURE,
                ):
                    raise
                # Fresh output folder: a failed attempt may have left an incomplete picture.
                _remove_contents(run_dir)
                log.info(
                    "retrying avatar %s from its text description (%s)", job.job_id, exc.reason
                )
                produced = self.provider.generate(job.prompt, run_dir, job.cancel)
            # Accept only a file the provider left inside this job's own folder.
            if not produced.resolve().is_relative_to(run_dir.resolve()):
                raise ImageProviderError(REASON_NO_PICTURE, "the picture is outside the job folder")
            try:
                return store_picture(
                    produced,
                    images_dir,
                    max_edge=AVATAR_IMAGE_EDGE if job.avatar else self.max_edge,
                )
            except PermissionError as exc:
                raise ImageProviderError(REASON_NO_PICTURE, denied_message(exc)) from exc
        finally:
            try:
                remove_job_dir(job_dir, self.work_root)
            except (OSError, ValueError) as exc:
                log.warning("could not remove job folder %s: %s", job_dir, exc)

    async def _run(self, job: _Job) -> None:
        image_id: str | None = None
        reason: str | None = None
        try:
            async with self._slot(job):
                if self._stopping or job.cancel.is_set():
                    reason = REASON_SHUTDOWN
                else:
                    image_id = await asyncio.to_thread(self._work, job)
        except asyncio.CancelledError:
            job.cancel.set()  # the worker thread kills its tool and stops
            self._jobs.pop((*job.key, job.job_id), None)
            raise
        except ImageProviderError as exc:
            reason = exc.reason
            log.warning("picture %s failed (%s): %s", job.job_id, exc.reason, exc)
        except BadPictureError as exc:
            reason = REASON_BAD_PICTURE
            log.warning("picture %s refused (%s): %s", job.job_id, exc.reason, exc)
        except Exception:
            reason = REASON_ERROR
            log.exception("picture %s failed unexpectedly", job.job_id)
        try:
            await self._finish(job, image_id, reason or REASON_ERROR)
        except Exception:
            log.exception("could not record the result of picture %s", job.job_id)
        finally:
            self._jobs.pop((*job.key, job.job_id), None)

    async def _finish(self, job: _Job, image_id: str | None, reason: str) -> None:
        recorded: dict[str, Any] = {}

        def decide(state: GameState) -> Sequence[tuple[str, object]]:
            if job.job_id not in state.open_jobs:
                return []  # closed meanwhile; nothing to record
            if image_id is not None:
                if image_id in state.rejected_images:
                    # Its file is (or is about to be) deleted by that reject: never offer it.
                    recorded["reason"] = REASON_REJECTED
                    return [("image_failed", {"job_id": job.job_id, "reason": REASON_REJECTED})]
                taken = (
                    image_id in _pending_ids(state)
                    or image_id in state.approved_images
                    or image_id == state.main_image_id
                )
                if not taken:
                    recorded["ready"] = True
                    return [("image_ready", {"job_id": job.job_id, "image_id": image_id})]
                recorded["reason"] = REASON_DUPLICATE
                return [("image_failed", {"job_id": job.job_id, "reason": REASON_DUPLICATE})]
            recorded["reason"] = reason
            return [("image_failed", {"job_id": job.job_id, "reason": reason})]

        try:
            await self.engine.transact(job.campaign_id, job.session_id, decide)
        except AppError as exc:
            # The session ended (or the job was closed) meanwhile: keep no unrecorded file.
            log.info("picture %s not recorded: %s", job.job_id, exc.message)
            if image_id is not None and not recorded.get("ready"):
                await self._delete_if_unreferenced(job.key, image_id)
            return
        if image_id is not None and recorded.get("reason") == REASON_REJECTED:
            # A rejected id can never be pending again, so a file this job (re)wrote under it
            # is nobody's and goes now.
            await self._delete_if_unreferenced(job.key, image_id)
        await self.publish_pending(job.campaign_id, job.session_id)
        failed = recorded.get("reason")
        if isinstance(failed, str):
            self.engine.publish(
                job.campaign_id,
                job.session_id,
                Topic.notices,
                dict(notice_payload("warn", "image", failure_notice_text(failed))),
            )

    async def _delete_if_unreferenced(self, key: SessionKey, image_id: str) -> None:
        try:
            state = (await self.engine.load(*key)).state
        except AppError:
            return
        if state.status != STATUS_ENDED and image_id in _pending_ids(state):
            return
        if image_id in state.approved_images or image_id == state.main_image_id:
            return
        with contextlib.suppress(OSError, ValueError):
            await asyncio.to_thread(delete_picture, self.engine.paths.images_dir(*key), image_id)

    async def publish_pending(self, campaign_id: str, session_id: str) -> None:
        """Publish ``images.pending`` ``{pending: [{image_id, purpose, seat}]}`` for a session."""
        handle = await self.engine.load(campaign_id, session_id)
        pending = copy.deepcopy(handle.state.pending_images)
        self.engine.publish(campaign_id, session_id, Topic.images_pending, {"pending": pending})

    # -- lifecycle ---------------------------------------------------------------------------------

    async def wait_idle(self) -> None:
        """Wait until every job (running or waiting) has finished and recorded its result."""
        while self._jobs:
            tasks = [job.task for job in list(self._jobs.values()) if job.task is not None]
            if not tasks:
                return
            await asyncio.gather(*tasks, return_exceptions=True)

    async def shutdown(self) -> None:
        """Stop every job: kill running tools, end waiting jobs, wait (bounded) for them."""
        self._stopping = True
        jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel.set()
        tasks = [job.task for job in jobs if job.task is not None]
        if not tasks:
            return
        _done, still_running = await asyncio.wait(tasks, timeout=self.shutdown_grace_s)
        for task in still_running:
            task.cancel()
        if still_running:
            log.warning("%d picture job(s) did not stop in time", len(still_running))
            await asyncio.wait(still_running, timeout=1.0)


__all__ = [
    "JOB_MARKER_NAME",
    "JOB_RUN_DIRNAME",
    "PURPOSE_SCENE",
    "REASON_BAD_PICTURE",
    "REASON_DUPLICATE",
    "REASON_ERROR",
    "REASON_REJECTED",
    "REASON_SHUTDOWN",
    "ImageJobQueue",
    "failure_notice_text",
    "is_job_dir",
    "job_id_for",
    "job_run_dir",
    "make_job_dir",
    "remove_job_dir",
    "startup_cleanup",
]
