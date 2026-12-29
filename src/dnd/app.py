"""FastAPI application factory and lifespan wiring."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from dnd.api import campaigns as campaigns_api
from dnd.api import sessions as sessions_api
from dnd.clock import Clock, utc_now_iso
from dnd.config import Settings, load_settings
from dnd.core.errors import AppError
from dnd.game.engine import Engine
from dnd.storage.paths import DataPaths

log = logging.getLogger(__name__)


def error_body(code: str, message: str) -> dict[str, dict[str, str]]:
    return {"error": {"code": code, "message": message}}


async def _app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return JSONResponse(status_code=exc.status, content=error_body(exc.code, exc.message))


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


def create_app(settings: Settings | None = None, clock: Clock = utc_now_iso) -> FastAPI:
    """Build the app. ``settings`` defaults to :func:`dnd.config.load_settings`."""
    settings = settings or load_settings()
    paths = DataPaths(settings.data_dir)
    engine = Engine(paths, clock=clock)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info("data directory: %s", paths.data_dir)
        if not paths.campaigns_dir.is_dir():
            log.warning("no campaigns folder yet under %s (fresh install?)", paths.data_dir)
        recovered = engine.recover_open_sessions()
        if recovered:
            log.info("loaded open session(s): %s", recovered)
        yield

    app = FastAPI(title="dollhouses-and-dragons", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(Exception, _unexpected_error_handler)
    app.include_router(campaigns_api.router)
    app.include_router(sessions_api.router)
    return app
