"""Shared FastAPI dependencies: the engine and the data paths live on ``app.state``."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from dnd.game.engine import Engine
from dnd.storage.paths import DataPaths


def get_engine(request: Request) -> Engine:
    engine = request.app.state.engine
    assert isinstance(engine, Engine)
    return engine


def get_paths(request: Request) -> DataPaths:
    return get_engine(request).paths


EngineDep = Annotated[Engine, Depends(get_engine)]
PathsDep = Annotated[DataPaths, Depends(get_paths)]
