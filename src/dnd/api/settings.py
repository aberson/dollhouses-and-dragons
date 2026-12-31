"""Parent-only pacing, microphone and text-model settings."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt

from dnd.ai.prompts import DEFAULT_PICTURE_STYLE, PICTURE_RULES
from dnd.api.auth_dep import require_parent
from dnd.api.deps import EngineDep
from dnd.config import MAX_PICTURE_STYLE_CHARS, SETTING_LIMITS, TEXT_DEFAULTS, TEXT_MODEL_CHOICES
from dnd.core.errors import AppError
from dnd.core.text import strip_controls
from dnd.settings import settings_values

router = APIRouter(prefix="/api/settings", dependencies=[Depends(require_parent)])


class ModelSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str
    model: str


class ParentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suggest_interval_s: StrictInt | None = None
    drip_interval_s: StrictInt | None = None
    suggestions_per_call: StrictInt | None = None
    suggestions_paused: StrictBool | None = None
    text_models: dict[str, ModelSelection] | None = None
    picture_interval_s: StrictInt | None = None
    picture_style: str | None = None
    picture_rule_gentle: StrictBool = True
    picture_rule_kind_creatures: StrictBool = True
    picture_rule_no_words: StrictBool = True
    mic_paused: StrictBool | None = None
    pictures_paused: StrictBool | None = None


@router.get("")
def get_settings(engine: EngineDep) -> dict[str, Any]:
    values, _ = settings_values(engine.paths, engine.current_session_snapshot())
    return {
        "values": values,
        "limits": SETTING_LIMITS,
        "text_model_choices": TEXT_MODEL_CHOICES,
        "picture_style_default": DEFAULT_PICTURE_STYLE,
        "picture_rules": [{"key": key, "sentence": text} for key, text in PICTURE_RULES.items()],
        "picture_style_max": MAX_PICTURE_STYLE_CHARS,
    }


@router.put("")
async def put_settings(engine: EngineDep, body: ParentSettings, request: Request) -> dict[str, Any]:
    changes = body.model_dump(exclude_none=True, exclude_unset=True)
    if body.picture_style is not None:
        changes["picture_style"] = strip_controls(body.picture_style)
        if len(changes["picture_style"]) > MAX_PICTURE_STYLE_CHARS:
            raise AppError("picture_style is outside its limits", code="out_of_range", status=422)
    for name, limits in SETTING_LIMITS.items():
        if name in changes and not limits["min"] <= changes[name] <= limits["max"]:
            raise AppError(f"{name} is outside its limits", code="out_of_range", status=422)
    for task, choice in (body.text_models or {}).items():
        if task not in TEXT_DEFAULTS or not any(
            (choice.provider, choice.model) == (item["provider"], item["model"])
            for item in TEXT_MODEL_CHOICES
        ):
            raise AppError("Unknown task or model selection", code="invalid_model", status=422)
    # Each new session starts from its own interval option.
    session = await asyncio.to_thread(engine.current_session_snapshot)
    session_setting = body.picture_interval_s is not None or body.pictures_paused is not None
    if session_setting and session is None:
        raise AppError("Open a session to set picture timing", code="no_open_session", status=409)
    suggester = request.app.state.suggester
    async with suggester.lock:
        values, _ = await asyncio.to_thread(settings_values, engine.paths, session, changes)
        suggester.settings_changed(values["suggestions_paused"])
    if body.mic_paused is not None:
        await request.app.state.audio.refresh()
    return {"values": values}
