"""Write a JSON file through a temporary file and an atomic rename."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Final

# On Windows a reader holding the target open makes os.replace fail with PermissionError for a
# moment; retry briefly instead of failing the write.
_REPLACE_ATTEMPTS: Final = 5
_REPLACE_RETRY_DELAY_S: Final = 0.02


def _replace_with_retry(src: Path, dst: Path) -> None:
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_RETRY_DELAY_S)


def write_json_atomic(path: Path, payload: Any) -> None:
    """Write ``payload`` as JSON to ``path`` so readers never see a half-written file.

    The data goes to a temporary file in the same folder, is flushed and synced, and is then
    renamed over ``path`` with :func:`os.replace` (atomic on the same volume).
    """
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    write_bytes_atomic(path, text.encode("utf-8"))


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Replace a file with fully written, synced bytes in its own directory."""
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise


# The reader side of the same race: while os.replace swaps the file in, Windows can refuse an
# open of the target with PermissionError (a sharing violation) for a moment. Retry with a short,
# growing delay (0.45 s in total) so a poll does not turn that moment into a 500. Blocking:
# call it from a worker thread, never on the event loop.
_READ_ATTEMPTS: Final = 10
_READ_RETRY_DELAY_S: Final = 0.01


def read_json(path: Path) -> Any:
    """Read and parse a JSON file, retrying briefly while Windows refuses the open.

    A missing file or bad JSON is not retried; the last PermissionError is raised if the file
    stays locked.
    """
    for attempt in range(_READ_ATTEMPTS):
        try:
            text = path.read_text(encoding="utf-8")
        except PermissionError:
            if attempt == _READ_ATTEMPTS - 1:
                raise
            time.sleep(_READ_RETRY_DELAY_S * (attempt + 1))
            continue
        return json.loads(text)
    raise AssertionError("unreachable")  # pragma: no cover
