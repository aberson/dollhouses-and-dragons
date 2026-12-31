"""FastAPI application factory and lifespan wiring."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from dnd.ai.claude_cli import ClaudeTextProvider
from dnd.ai.codex_cli import CodexImageProvider
from dnd.ai.codex_text import CodexTextProvider
from dnd.ai.image_jobs import ImageJobQueue, startup_cleanup
from dnd.ai.providers import FakeImageProvider, FakeTextProvider, ImageProvider, TextProvider
from dnd.ai.suggester import Suggester
from dnd.ai.summarizer import CampaignSummaries
from dnd.api import auth as auth_api
from dnd.api import campaigns as campaigns_api
from dnd.api import child as child_api
from dnd.api import files as files_api
from dnd.api import images as images_api
from dnd.api import play as play_api
from dnd.api import players as players_api
from dnd.api import sessions as sessions_api
from dnd.api import settings as settings_api
from dnd.api import shelf as shelf_api
from dnd.api.host_guard import (
    HostAllowListMiddleware,
    allowed_hosts,
    allowed_origins,
    lan_access_warning,
)
from dnd.audio.pipeline import AudioPipeline
from dnd.clock import AuthClock, Clock, utc_now, utc_now_iso
from dnd.config import Settings, load_settings
from dnd.core.auth import prune_tokens, revoke_session_tokens
from dnd.core.bind_guard import check_bind_safe
from dnd.core.errors import AppError, FrontendNotBuiltError, NotFoundError, error_body
from dnd.core.pairing import PairRateLimiter, delete_session_codes
from dnd.core.pin import pin_is_set
from dnd.core.pin_rate_limit import KeyedPinRateLimiter
from dnd.core.pubsub import PubSub
from dnd.db import connect, db_path, init_db
from dnd.game.engine import Engine
from dnd.storage.campaigns import list_campaigns
from dnd.storage.paths import DataPaths, resolve_inside
from dnd.ws import server as ws_server
from dnd.ws.envelope import build_envelope
from dnd.ws.heartbeat import heartbeat_config
from dnd.ws.topics import Topic, notice_payload

log = logging.getLogger(__name__)


async def _app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return JSONResponse(
        status_code=exc.status, content=error_body(exc.code, exc.message), headers=exc.headers
    )


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", ()) if p != "body")
        parts.append(f"{loc}: {err.get('msg', 'invalid')}" if loc else str(err.get("msg")))
    message = "; ".join(parts) or "invalid request"
    return JSONResponse(status_code=422, content=error_body("invalid_request", message))


async def _http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(code, str(exc.detail)),
        headers=getattr(exc, "headers", None),
    )


async def _unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content=error_body("internal_error", "internal error"))


# --- the built frontend (frontend/dist) --------------------------------------------------------

INDEX_FILE: Final = "index.html"
ASSETS_DIRNAME: Final = "assets"
# Top-level page routes that load the single-page app; React routes inside it (``routeFor``).
SPA_PAGES: Final = ("parent", "child")
_NOT_BUILT_MESSAGE: Final = "the frontend is not built; run `npm run build` in frontend/"


def _index_response(dist: Path) -> FileResponse:
    index = dist / INDEX_FILE
    if not index.is_file():
        raise FrontendNotBuiltError(_NOT_BUILT_MESSAGE)
    # The page names hashed asset files, so it must be re-fetched after each build.
    return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})


def _asset_response(dist: Path, relative: str) -> FileResponse:
    assets = dist / ASSETS_DIRNAME
    if not assets.is_dir():
        raise FrontendNotBuiltError(_NOT_BUILT_MESSAGE)
    if relative == "":
        raise NotFoundError("not found")
    # resolve_inside refuses absolute and drive paths, ``..`` segments, device names and anything
    # whose resolved form (after links) is outside ``assets``.
    target = resolve_inside(assets, relative)
    if not target.is_file():
        raise NotFoundError("not found")
    return FileResponse(target)


def add_frontend_routes(app: FastAPI, dist: Path) -> None:
    """Serve ``dist`` at ``/``, ``/parent``, ``/child`` (and sub-paths) and ``/assets/...``.

    Explicit routes rather than a catch-all, so an unknown ``/api/...`` path still gets the JSON
    404 (and a wrong method on an API route still gets 405). No page route ever serves a file
    other than ``index.html``; files are served only from ``dist/assets``.
    """

    # Plain ``def``: the file checks are blocking calls, so they run in the threadpool.
    def index_page() -> FileResponse:
        return _index_response(dist)

    def spa_page(rest: str) -> FileResponse:
        return _index_response(dist)

    def asset(rest: str) -> FileResponse:
        return _asset_response(dist, rest)

    app.add_api_route("/", index_page, methods=["GET"], include_in_schema=False)
    for page in SPA_PAGES:
        app.add_api_route(f"/{page}", index_page, methods=["GET"], include_in_schema=False)
        app.add_api_route(
            f"/{page}/{{rest:path}}", spa_page, methods=["GET"], include_in_schema=False
        )
    app.add_api_route(
        f"/{ASSETS_DIRNAME}/{{rest:path}}", asset, methods=["GET"], include_in_schema=False
    )


def check_startup_bind(bind_host: str | None, database: Path) -> None:
    """The bind guard: a non-loopback or unknown bind address needs a parent PIN.

    Raises ``BindGuardError`` (code ``lan_bind_requires_pin``).
    """
    conn = connect(database)
    try:
        pin_set = pin_is_set(conn)
    finally:
        conn.close()
    check_bind_safe(bind_host, pin_set=pin_set)


def prepare_database(bind_host: str | None, database: Path) -> None:
    """Startup database work: create the tables, run the bind guard, drop dead token rows."""
    init_db(database)
    log.info("auth database: %s", database)
    check_startup_bind(bind_host, database)
    conn = connect(database)
    try:
        pruned = prune_tokens(conn)
    finally:
        conn.close()
    if pruned:
        log.info("removed %d expired or revoked token(s)", pruned)


def end_session_auth(database: Path, campaign_id: str, session_id: str) -> None:
    """Revoke child tokens and pairing codes before the end event can be appended."""
    conn = connect(database)
    try:
        tokens = revoke_session_tokens(conn, campaign_id, session_id)
        delete_session_codes(conn, campaign_id, session_id)
    finally:
        conn.close()
    log.info("session %s/%s ended: revoked %d child token(s)", campaign_id, session_id, tokens)


def default_image_provider(settings: Settings) -> ImageProvider:
    """The picture provider the settings name (``codex``, or ``fake`` for development)."""
    if settings.image_provider == "fake":
        return FakeImageProvider()
    return CodexImageProvider()


def create_app(
    settings: Settings | None = None,
    clock: Clock = utc_now_iso,
    *,
    bind_host: str | None = None,
    auth_now: AuthClock = utc_now,
    image_provider: ImageProvider | None = None,
    text_providers: dict[str, TextProvider] | None = None,
) -> FastAPI:
    """Build the app. ``settings`` defaults to :func:`dnd.config.load_settings`.

    ``bind_host`` is the address the caller will really bind (``dnd.main`` passes the host it
    hands to uvicorn). When it is ``None`` the bind address cannot be proven, so the lifespan
    refuses to start unless a parent PIN is set (fails closed with ``lan_bind_requires_pin``).
    ``auth_now`` is the clock for token and pairing-code expiry (tests move it forward).
    ``image_provider`` defaults to the one the settings name (:func:`default_image_provider`).
    """
    settings = settings or load_settings()
    paths = DataPaths(settings.data_dir)
    pubsub = PubSub()
    engine = Engine(paths, clock=clock, pubsub=pubsub)
    audio = AudioPipeline(engine)
    if text_providers is None:
        text_providers = (
            {"claude": FakeTextProvider(), "codex": FakeTextProvider()}
            if os.environ.get("DND_TEXT_PROVIDER") == "fake"
            else {"claude": ClaudeTextProvider(), "codex": CodexTextProvider()}
        )
    providers = text_providers
    database = db_path(paths.data_dir)
    engine.revoke_session_tokens = lambda cid, sid: end_session_auth(database, cid, sid)
    work_root = settings.resolved_work_dir()
    image_jobs = ImageJobQueue(
        engine, image_provider or default_image_provider(settings), work_root
    )
    hosts = allowed_hosts(
        settings.port,
        lan_ip=settings.lan_ip,
        bind_host=bind_host,
        dev_port=settings.dev_port,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info("data directory: %s", paths.data_dir)
        # Blocking file and SQLite work runs in a worker thread, never on the event loop.
        # Defense in depth: dnd.main runs the same bind guard before uvicorn starts.
        await asyncio.to_thread(prepare_database, bind_host, database)
        lan_warning = lan_access_warning(bind_host, settings.lan_ip)
        if lan_warning is not None:
            log.warning("%s", lan_warning)
        if not paths.campaigns_dir.is_dir():
            log.warning("no campaigns folder yet under %s (fresh install?)", paths.data_dir)
        if (settings.frontend_dist / INDEX_FILE).is_file():
            log.info("serving the built frontend from %s", settings.frontend_dist)
        else:
            log.warning("no built frontend at %s; run `npm run build`", settings.frontend_dist)
        recovered = await asyncio.to_thread(engine.recover_open_sessions)
        if recovered:
            log.info("loaded open session(s): %s", recovered)
        # Restart recovery closed any unfinished picture job; drop what such jobs left behind.
        log.info("picture job folder: %s", work_root)
        leftovers = await asyncio.to_thread(startup_cleanup, paths, work_root, recovered)
        if leftovers:
            log.info("removed %d leftover picture job folder(s) or staging file(s)", leftovers)
        # Producers on other threads publish through pubsub.publish_threadsafe onto this loop.
        pubsub.bind_loop(asyncio.get_running_loop())

        def summary_notice() -> None:
            payload = notice_payload("warn", "text", "Saved a short event recap instead.")
            pubsub.publish_threadsafe(build_envelope(Topic.notices, dict(payload)))

        summaries = CampaignSummaries(paths, providers, summary_notice)
        app.state.summaries = summaries
        for campaign in await asyncio.to_thread(list_campaigns, paths):
            await asyncio.to_thread(summaries.finish, campaign.id)
        loop = asyncio.get_running_loop()

        def close_audio(cid: str, sid: str) -> None:
            asyncio.run_coroutine_threadsafe(audio.close((cid, sid)), loop).result()

        engine.add_session_ended_hook(close_audio)
        await audio.refresh()
        suggester = Suggester(engine, audio, providers)
        app.state.suggester = suggester
        suggestion_timer = asyncio.create_task(suggester.run())
        timer = asyncio.create_task(image_jobs.run_timer())
        try:
            yield
        finally:
            # Kill running picture tools (whole process trees) before the loop goes away.
            timer.cancel()
            with suppress(asyncio.CancelledError):
                await timer
            suggestion_timer.cancel()
            with suppress(asyncio.CancelledError):
                await suggestion_timer
            await suggester.shutdown()
            await audio.close()
            engine.remove_session_ended_hook(close_audio)
            await image_jobs.shutdown()
            pubsub.bind_loop(None)

    # No /docs, /redoc or /openapi.json: they would describe the API to anyone on the network.
    app = FastAPI(
        title="dollhouses-and-dragons",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.db_path = database
    app.state.bind_host = bind_host
    app.state.pin_limiter = KeyedPinRateLimiter()
    app.state.pair_limiter = PairRateLimiter()
    app.state.auth_now = auth_now
    app.state.pubsub = pubsub
    app.state.audio = audio
    app.state.image_jobs = image_jobs
    # The WebSocket Origin allow-list is derived from the Host allow-list, never kept by hand.
    app.state.ws_origins = allowed_origins(hosts)
    app.state.ws_heartbeat = heartbeat_config()
    app.state.ws_limits = ws_server.ConnectionLimits()
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(Exception, _unexpected_error_handler)
    app.include_router(auth_api.router)
    app.include_router(campaigns_api.router)
    app.include_router(sessions_api.router)
    app.include_router(settings_api.router)
    app.include_router(players_api.router)
    app.include_router(play_api.router)
    app.include_router(child_api.router)
    app.include_router(images_api.router)
    app.include_router(files_api.router)
    app.include_router(shelf_api.router)
    app.include_router(ws_server.build_router())
    add_frontend_routes(app, settings.frontend_dist)
    # Runs before every route, the WebSocket and the frontend pages: DNS-rebinding defense.
    app.add_middleware(HostAllowListMiddleware, allowed=hosts)
    return app
