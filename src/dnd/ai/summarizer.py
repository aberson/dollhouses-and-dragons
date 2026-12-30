"""Parent-only campaign memory and restartable end-of-session storage operations."""

from __future__ import annotations

import json
import threading

from dnd.ai.prompts import summary_prompt
from dnd.ai.providers import TextProvider
from dnd.game.state import GameState
from dnd.settings import settings_values
from dnd.storage.atomic import write_bytes_atomic
from dnd.storage.campaigns import read_campaign, save_characters, save_story
from dnd.storage.eventlog import read_event_log
from dnd.storage.paths import IMAGE_ID_RE, DataPaths


def session_summary(
    paths: DataPaths, cid: str, sid: str, providers: dict[str, TextProvider]
) -> str:
    path = paths.summary_file(cid, sid)
    if path.exists():
        return path.read_text(encoding="utf-8")
    previous = read_campaign(paths, cid)["story_so_far"]
    events = read_event_log(paths.events_file(cid, sid)).events
    digest = "\n".join(
        f"{event.seq}. {event.type}: {json.dumps(event.data, ensure_ascii=False)}"
        for event in events
        if event.type not in {"suggestion_offered", "steer_note"}
    )
    prompt = summary_prompt(previous, digest)
    values, _ = settings_values(paths, (cid, sid))
    model = values["text_models"]["summary"]
    try:
        provider = providers[model["provider"]]
        summary = provider.generate(prompt, model["model"], threading.Event()).strip()
    except Exception:
        summary = ""
    summary = summary or "\n".join(filter(None, (previous, digest, "Session complete.")))
    write_bytes_atomic(path, summary.encode("utf-8"))
    return summary


def remove_unapproved(paths: DataPaths, cid: str, sid: str, state: GameState) -> None:
    for image in paths.images_dir(cid, sid).glob("img-*.jpg"):
        if IMAGE_ID_RE.fullmatch(image.name) and image.name not in state.approved_images:
            image.unlink(missing_ok=True)


def prepare_end(
    paths: DataPaths, cid: str, sid: str, state: GameState, providers: dict[str, TextProvider]
) -> None:
    summary = session_summary(paths, cid, sid, providers)
    save_story(paths, cid, summary)
    save_characters(paths, cid, sid, state)
    remove_unapproved(paths, cid, sid, state)
