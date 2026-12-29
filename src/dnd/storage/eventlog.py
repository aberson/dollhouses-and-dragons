"""The append-only ``events.jsonl`` file: one JSON object per line.

Only ``game/engine.py`` calls :func:`append_event` (it holds the per-session lock and assigns
``seq``). Each append is one ``write`` of one complete line followed by flush and fsync.

On load, a last line that is truncated or not valid JSON (or fails the top-level event shape) is
skipped and reported. A bad line anywhere else means the file is corrupt and loading refuses.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dnd.core.errors import EventLogCorruptError
from dnd.game.events import Event, event_from_record

BAD_TAIL_SUFFIX = ".bad"
_RAW_PREVIEW_BYTES = 200


@dataclass(frozen=True)
class SkippedLine:
    line_number: int
    offset: int
    reason: str
    raw_preview: str


@dataclass(frozen=True)
class EventLogLoad:
    events: list[Event]
    skipped: list[SkippedLine] = field(default_factory=list)
    good_length: int = 0
    total_length: int = 0

    @property
    def last_seq(self) -> int:
        return self.events[-1].seq if self.events else 0


def encode_event(event: Event) -> bytes:
    text = json.dumps(event.to_record(), ensure_ascii=False, separators=(",", ":"))
    # Escape the Unicode line separators too, so line-splitting tools never cut a record.
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return (text + "\n").encode("utf-8")


def _parse_line(raw: bytes, prev_seq: int) -> Event:
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"not valid JSON: {exc}") from exc
    event = event_from_record(record)
    if event.seq <= prev_seq:
        raise ValueError(f"seq {event.seq} does not increase after {prev_seq}")
    return event


def read_event_log(path: Path) -> EventLogLoad:
    """Read every good event; skip and report a bad last line; refuse a bad middle line."""
    if not path.is_file():
        return EventLogLoad(events=[])
    blob = path.read_bytes()
    total = len(blob)
    # Split into (offset, line-without-newline) pairs; a trailing newline yields no extra line.
    lines: list[tuple[int, bytes]] = []
    start = 0
    while start < total:
        end = blob.find(b"\n", start)
        if end == -1:
            lines.append((start, blob[start:]))
            break
        lines.append((start, blob[start:end]))
        start = end + 1

    events: list[Event] = []
    skipped: list[SkippedLine] = []
    good_length = 0
    prev_seq = 0
    last_index = len(lines) - 1
    for index, (offset, raw) in enumerate(lines):
        try:
            if raw.strip() == b"":
                raise ValueError("blank line")
            event = _parse_line(raw, prev_seq)
        except ValueError as exc:
            if index == last_index:
                skipped.append(
                    SkippedLine(
                        line_number=index + 1,
                        offset=offset,
                        reason=str(exc),
                        raw_preview=raw[:_RAW_PREVIEW_BYTES].decode("utf-8", errors="replace"),
                    )
                )
                break
            raise EventLogCorruptError(
                f"events.jsonl line {index + 1} is not a valid event: {exc}"
            ) from exc
        events.append(event)
        prev_seq = event.seq
        good_length = min(offset + len(raw) + 1, total)
    return EventLogLoad(events=events, skipped=skipped, good_length=good_length, total_length=total)


def repair_tail(path: Path, load: EventLogLoad) -> None:
    """Move a skipped last line into ``events.jsonl.bad`` and cut it from the log.

    Afterwards the log ends with a newline, so the next append starts a fresh line and continues
    from the last good ``seq``. Does nothing for a clean file.
    """
    if not path.is_file():
        return
    if load.skipped:
        blob = path.read_bytes()
        bad = blob[load.good_length :]
        sidecar = path.with_name(path.name + BAD_TAIL_SUFFIX)
        with sidecar.open("ab") as handle:
            handle.write(bad + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        with path.open("r+b") as handle:
            handle.truncate(load.good_length)
            handle.flush()
            os.fsync(handle.fileno())
    size = path.stat().st_size
    if size > 0:
        with path.open("rb") as handle:
            handle.seek(size - 1)
            last = handle.read(1)
        if last != b"\n":
            with path.open("ab") as handle:
                handle.write(b"\n")
                handle.flush()
                os.fsync(handle.fileno())


def append_event(path: Path, event: Event) -> None:
    """Write one complete line in a single ``write`` call, then flush and fsync."""
    line = encode_event(event)
    with path.open("ab") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())
