"""Generate a parent-only batch in the background, then release and approve individual cards."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from contextlib import suppress
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dnd.ai.prompts import STANDING_SCHEMA, SUGGESTION_SCHEMA, standing_prompt, suggestion_prompt
from dnd.ai.providers import TextProvider
from dnd.api.play import ActionSetBody, ShowOptions, clean_action_set, decide_show, decide_state
from dnd.api.players import decide_set_character
from dnd.audio.pipeline import AudioPipeline
from dnd.config import SUGGESTION_TTL_S
from dnd.core.errors import AppError, NotFoundError
from dnd.core.text import clean_text
from dnd.game.engine import Engine
from dnd.game.events import SUGGESTION_KINDS
from dnd.game.state import STATUS_LOBBY, GameState, current_turn
from dnd.settings import settings_values
from dnd.storage.campaigns import list_characters, read_campaign
from dnd.ws.topics import Topic

log = logging.getLogger(__name__)
type Key = tuple[str, str]
type Card = dict[str, Any]


class Suggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    title: str = Field(min_length=1, max_length=80)
    detail: str = Field(min_length=1, max_length=500)
    choices: list[str] | None = None
    seat: str | None = Field(default=None, pattern=r"^p[1-8]$")

    @model_validator(mode="after")
    def validate_shape(self) -> Suggestion:
        if self.kind not in SUGGESTION_KINDS:
            raise ValueError("unknown suggestion kind")
        if (self.kind == "character") != (self.seat is not None):
            raise ValueError("only a character needs a seat")
        if (self.kind == "action_set") != (self.choices is not None):
            raise ValueError("only an action set needs choices")
        self.title = clean_text(self.title, "title")
        self.detail = clean_text(self.detail, "detail")
        if self.kind in ("npc", "enemy") and len(self.title) > 60:
            raise ValueError("cast name too long")
        if self.choices is not None:
            self.choices = clean_action_set(ActionSetBody(prompt=self.title, choices=self.choices))[
                "choices"
            ]
        return self


def parse_batch(raw: str, limit: int, state: GameState) -> tuple[list[Card], bool]:
    # The plain-text fallback also accepts a JSON code fence with a short introductory sentence.
    text = raw.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        opening = re.search(r"(?im)^[ \t]*```(?:json)?[ \t]*\r?$", text)
        if opening:
            content = text[opening.end() :]
            closing = re.search(r"(?m)^[ \t]*```[ \t]*\r?$", content)
            if not closing:
                raise ValueError("unclosed JSON fence") from None
            text = content[: closing.start()]
        starts = [pos for char in ("{", "[") if (pos := text.find(char)) >= 0]
        if not starts:
            raise ValueError("missing JSON reply") from None
        data, _ = json.JSONDecoder().raw_decode(text[min(starts) :])
    rows = data.get("suggestions") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("missing suggestions array")
    valid: list[Card] = []
    invalid = False
    for row in rows[:limit]:
        try:
            suggestion = Suggestion.model_validate(row)
            if (suggestion.kind == "character") != (state.status == STATUS_LOBBY):
                raise ValueError("wrong suggestion for the session phase")
            if suggestion.seat and not any(p["seat"] == suggestion.seat for p in state.players):
                raise ValueError("unknown player seat")
            valid.append(suggestion.model_dump(exclude_none=True))
        except (ValueError, AppError):
            invalid = True
    return valid, invalid


class StandingSet:
    """One parent-only suggestion and one independent provider call for the open session."""

    def __init__(self) -> None:
        self.value: Card | None = None
        self.job: asyncio.Task[str] | None = None
        self.cancel = threading.Event()
        self.context: object = None
        self.transcript: object = None
        self.called_at = float("-inf")
        self.ready_at = float("-inf")
        self.another: Key | None = None

    def clear(self) -> None:
        self.cancel.set()
        self.value = None
        self.context = None
        self.another = None

    def tick(
        self,
        key: Key,
        state: GameState,
        lines: list[dict[str, Any]],
        provider: TextProvider,
        model: str,
        now: float,
        wake: asyncio.Event,
    ) -> bool:
        turn = current_turn(state)
        actor = state.encounter["order"][state.encounter["index"]] if state.encounter else None
        context = (dict(state.scene), actor, turn, state.rounds[0]["id"] if state.rounds else None)
        changed = False
        if self.job is not None and self.job.done():
            try:
                reply = self.job.result()
                if self.context == context:
                    data = json.loads(reply)
                    if not isinstance(data, dict) or set(data) != {"prompt", "choices"}:
                        raise ValueError("Invalid suggested set")
                    result = clean_action_set(ActionSetBody.model_validate(data))
                    if not result["prompt"]:
                        raise ValueError("Missing suggested question")
                    self.value = result
                    self.ready_at = now
                    changed = True
            except Exception:
                log.info("Standing suggestion unavailable")
            self.job = None
        if self.job is not None or now - self.called_at < 20:
            return changed
        if (
            self.another != key
            and context == self.context
            and (lines == self.transcript or now - self.ready_at <= 60)
        ):
            return changed
        self.another = None
        self.context = context
        self.transcript = list(lines)
        self.called_at = now
        self.cancel = threading.Event()
        self.job = asyncio.create_task(
            asyncio.to_thread(
                provider.generate,
                standing_prompt(state.scene, turn, lines),
                model,
                self.cancel,
                STANDING_SCHEMA,
            )
        )
        self.job.add_done_callback(lambda _: wake.set())
        return changed


class Suggester:
    def __init__(
        self, engine: Engine, audio: AudioPipeline, providers: dict[str, TextProvider]
    ) -> None:
        self.engine = engine
        self.audio = audio
        self.providers = providers
        self.timer_clock: Callable[[], float] = time.monotonic
        self.key: Key | None = None
        self.phase = ""
        self.offers: dict[str, Card] = {}
        self.expired: set[str] = set()
        self.queue: deque[Card] = deque()
        self.last_call = 0.0
        self.last_release = float("-inf")
        self.last_input: object = None
        self.published: tuple[str, ...] = ()
        self.lock = asyncio.Lock()
        self.job: asyncio.Task[str] | None = None
        self.cancel = threading.Event()
        self.batch_limit = 0
        self.standing = StandingSet()
        self.force: Key | None = None
        self.wake = asyncio.Event()

    def request(self, key: Key) -> None:
        self.force = key
        self.wake.set()

    def settings_changed(self, paused: bool) -> None:
        if paused:
            had_set = self.standing.value is not None
            self.standing.clear()
            if had_set and self.key:
                self.engine.publish(
                    *self.key, Topic.suggestions, {"visible": self.visible(self.key)}
                )
            self.discard_pending()
        self.wake.set()

    def now(self) -> datetime:
        return datetime.fromisoformat(self.engine.clock())

    def visible(self, key: Key) -> list[Card]:
        if self.key != key or not self.offers:
            return []
        now = self.now()
        return [c for c in self.offers.values() if datetime.fromisoformat(c["expires_at"]) > now]

    def publish(self, key: Key) -> None:
        visible = self.visible(key)
        ids = tuple(card["id"] for card in visible)
        for expired_id in self.offers.keys() - set(ids):
            self.expired.add(expired_id)
            del self.offers[expired_id]
        if self.published != ids:
            self.published = ids
            self.engine.publish(*key, Topic.suggestions, {"visible": visible})

    def reset(self, key: Key | None, phase: str, now: float) -> None:
        self.standing.clear()
        self.standing.called_at = float("-inf")
        self.cancel.set()
        self.queue.clear()
        self.offers.clear()
        self.expired.clear()
        self.key = key
        self.phase = phase
        self.last_call = now
        self.last_release = float("-inf")
        self.last_input = None

    def notice(self, key: Key) -> None:
        self.engine.publish(
            *key,
            Topic.notices,
            {
                "level": "warn",
                "source": "text",
                "message": "No ideas came through. Try asking for an idea again.",
            },
        )

    async def tick(self) -> None:
        async with self.lock:
            key = await asyncio.to_thread(self.engine.current_session_snapshot)
            now = self.timer_clock()
            state = (await self.engine.load(*key)).state if key else None
            phase = state.status if state else ""
            if key != self.key or phase != self.phase:
                self.reset(key, phase, now)
            if not key or state is None:
                return
            values, options = await asyncio.to_thread(settings_values, self.engine.paths, key)
            if values["suggestions_paused"]:
                self.discard_pending()
                self.publish(key)
                return
            lines = list(self.audio.recent) if self.audio.key == key else []
            model = values["text_models"]["suggest"]
            provider = self.providers[model["provider"]]
            if phase == "playing" and self.standing.tick(
                key, state, lines, provider, model["model"], now, self.wake
            ):
                self.engine.publish(*key, Topic.suggestions, {"visible": self.visible(key)})
            if self.job and self.job.done():
                try:
                    reply = self.job.result()
                    if not self.cancel.is_set():
                        cards, _ = parse_batch(reply, self.batch_limit, state)
                        self.queue.extend(cards)
                        if not cards:
                            self.notice(key)
                except Exception:
                    if not self.cancel.is_set():
                        self.notice(key)
                finally:
                    self.job = None
            if self.queue and now - self.last_release >= values["drip_interval_s"]:
                card = self.queue.popleft()

                def offer(current: GameState) -> list[tuple[str, object]]:
                    if current.status != phase:
                        raise AppError("Session phase changed", status=409)
                    return [("suggestion_offered", {"suggestion": card})]

                event = (await self.engine.transact(*key, offer))[0]
                expires = datetime.fromisoformat(event.ts) + timedelta(seconds=SUGGESTION_TTL_S)
                sid = f"sug-{event.seq}"
                self.offers[sid] = {**card, "id": sid, "expires_at": expires.isoformat()}
                self.last_release = now
            self.publish(key)
            forced = self.force == key
            if self.job or (not forced and now - self.last_call < values["suggest_interval_s"]):
                return
            self.force = None
            campaign = await asyncio.to_thread(read_campaign, self.engine.paths, key[0])
            game = state.to_dict()
            turn = current_turn(state)
            if turn:
                game["current_turn"] = turn["current_name"]
            del game["version"]  # An offered card alone must never trigger another provider call.
            count = values["suggestions_per_call"]
            inputs = (game, options.get("seed"), campaign["story_so_far"], lines)
            if not forced and inputs == self.last_input:
                return
            self.last_input = inputs
            prompt = suggestion_prompt(
                game, options.get("seed"), campaign["story_so_far"], lines, count
            )
            self.last_call = now
            self.batch_limit = count
            self.cancel = threading.Event()
            self.job = asyncio.create_task(
                asyncio.to_thread(
                    provider.generate, prompt, model["model"], self.cancel, SUGGESTION_SCHEMA
                )
            )
            self.job.add_done_callback(lambda _: self.wake.set())

    def discard_pending(self) -> None:
        self.cancel.set()
        self.queue.clear()
        self.force = None

    async def run(self) -> None:
        while True:
            with suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), timeout=1)
            self.wake.clear()
            try:
                await self.tick()
            except Exception:
                log.exception("suggestion timer could not check the session")

    async def shutdown(self) -> None:
        self.cancel.set()
        self.standing.cancel.set()
        if self.standing.job:
            await asyncio.gather(self.standing.job, return_exceptions=True)
        if self.job:
            await asyncio.gather(self.job, return_exceptions=True)

    async def dismiss(self, key: Key, wanted: str) -> int:
        async with self.lock:
            if self.key != key or wanted not in self.offers:
                raise NotFoundError("No such visible suggestion")
            event = await self.engine.append(
                *key, "suggestion_dismissed", {"suggestion_id": wanted}
            )
            del self.offers[wanted]
            self.publish(key)
            return event.seq

    async def approve(self, key: Key, wanted: str, options: ShowOptions | None = None) -> int:
        async with self.lock:
            if key == self.key and wanted in self.expired:
                raise AppError("Suggestion expired", code="suggestion_expired", status=410)
            card = self.offers.get(wanted) if key == self.key else None
            if card is None:
                raise NotFoundError("No such visible suggestion")
            saved = {}
            if card["kind"] == "character":
                records = await asyncio.to_thread(list_characters, self.engine.paths, key[0])
                saved = {r["character_id"]: r["name"] for r in records}

            def decide(state: GameState) -> Sequence[tuple[str, object]]:
                if self.now() >= datetime.fromisoformat(card["expires_at"]):
                    raise AppError("Suggestion expired", code="suggestion_expired", status=410)
                kind, title, detail = card["kind"], card["title"], card["detail"]
                if kind == "character":
                    if state.status != STATUS_LOBBY:
                        raise AppError("Character suggestion is for the lobby", status=409)
                    changes = decide_set_character(
                        state, seat=card["seat"], character_name=title, saved=saved
                    )
                elif kind == "action_set":
                    changes = decide_show(
                        state, {"prompt": title, "choices": card["choices"]}, options
                    )
                elif kind in ("scene", "activity"):
                    changes = decide_state(state, f"{kind}_set", {"title": title, "detail": detail})
                else:
                    changes = decide_state(
                        state, f"{kind}_added", {"name": title, "detail": detail}
                    )
                return [("suggestion_approved", {"suggestion_id": wanted}), *changes]

            events = await self.engine.transact(*key, decide)
            del self.offers[wanted]
            self.publish(key)
            return events[-1].seq
