"""Parent-only campaign memory and restartable end-of-session storage operations."""

from __future__ import annotations

import json
import logging
import threading

from dnd.ai.prompts import summary_prompt
from dnd.ai.providers import TextProvider
from dnd.config import MAX_STORY_CHARS
from dnd.core.text import strip_controls
from dnd.game.state import GameState
from dnd.settings import settings_values
from dnd.storage.atomic import read_json, write_bytes_atomic, write_json_atomic
from dnd.storage.campaigns import read_campaign, save_characters, save_story
from dnd.storage.eventlog import read_event_log
from dnd.storage.paths import IMAGE_ID_RE, DataPaths


def session_summary(
    paths: DataPaths, cid: str, sid: str, providers: dict[str, TextProvider]
) -> str:
    path = paths.summary_file(cid, sid)
    checkpoint = path.with_suffix(".checkpoint.json")
    saved = read_json(checkpoint) if checkpoint.is_file() else {}
    log = read_event_log(paths.events_file(cid, sid))
    if saved.get("seq") == log.last_seq and path.is_file():
        return path.read_text(encoding="utf-8")
    # Keep the pre-session story even when an earlier End already updated campaign.json.
    previous = (
        saved["previous"] if saved else strip_controls(read_campaign(paths, cid)["story_so_far"])
    )[:MAX_STORY_CHARS]
    rows = []
    remaining = MAX_STORY_CHARS
    for event in reversed(log.events):
        if event.type in {"suggestion_offered", "steer_note"}:
            continue
        row = strip_controls(
            f"{event.seq}. {event.type}: {json.dumps(event.data, ensure_ascii=False)}"
        )
        rows.append(row[:remaining])
        remaining -= len(rows[-1]) + 1
        if remaining <= 0:
            break
    digest = " ".join(reversed(rows))
    prompt = summary_prompt(previous, digest)
    values, _ = settings_values(paths, (cid, sid))
    model = values["text_models"]["summary"]
    try:
        provider = providers[model["provider"]]
        summary = strip_controls(provider.generate(prompt, model["model"], threading.Event()))
    except Exception:
        summary = ""
    if not summary:
        logging.getLogger(__name__).warning("Using an event digest for session %s", sid)
        # Reserve space for this session, even if the earlier story already filled its budget.
        prior = previous[: MAX_STORY_CHARS // 2].rstrip()
        recent_budget = MAX_STORY_CHARS - len(prior + " ") if prior else MAX_STORY_CHARS
        recent = (digest or "Session complete.")[-recent_budget:]
        summary = " ".join(filter(None, (prior, recent)))
    summary = summary[:MAX_STORY_CHARS].rstrip()
    write_bytes_atomic(path, summary.encode("utf-8"))
    write_json_atomic(checkpoint, {"seq": log.last_seq, "previous": previous})
    return summary


def remove_unapproved(paths: DataPaths, cid: str, sid: str, state: GameState) -> None:
    for image in paths.images_dir(cid, sid).glob("img-*.jpg"):
        if IMAGE_ID_RE.fullmatch(image.name) and image.name not in state.approved_images:
            try:
                image.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).warning(
                    "Could not remove unapproved picture %s", image.name
                )


def prepare_end(
    paths: DataPaths, cid: str, sid: str, state: GameState, providers: dict[str, TextProvider]
) -> None:
    summary = session_summary(paths, cid, sid, providers)
    save_story(paths, cid, summary)
    save_characters(paths, cid, sid, state)
    remove_unapproved(paths, cid, sid, state)
