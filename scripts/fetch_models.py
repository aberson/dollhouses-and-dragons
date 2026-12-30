"""Fetch the 16 kHz Silero VAD model used by the host microphone."""

import os
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen

from dnd.config import load_settings

MODEL_URL = (
    "https://raw.githubusercontent.com/snakers4/silero-vad/v5.1.2/"
    "src/silero_vad/data/silero_vad.onnx"
)


def fetch(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "silero_vad.onnx"
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
        staged = Path(temp.name)
    try:
        with urlopen(MODEL_URL, timeout=60) as source, staged.open("wb") as out:
            shutil.copyfileobj(source, out)
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    print(fetch(load_settings().data_dir / "models"))
