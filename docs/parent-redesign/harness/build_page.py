"""Insert the report sections into parent-redesign.html and embed the pictures.

The built page is self-contained.

Usage:
    uv run --with pillow python docs/parent-redesign/harness/build_page.py <folder>

<folder> holds mock/m4-play-busy.png (a capture of the mock-up's busy moment).
Safe to run again: sections sit between marker comments.
"""

import base64
import io
import re
import sys
from pathlib import Path

from PIL import Image

root = Path(__file__).resolve().parents[1]
tmp = Path(sys.argv[1])
page = root / "parent-redesign.html"


def img(match: re.Match) -> str:
    rel, width = match.group(1), int(match.group(2))
    path = tmp / rel[4:] if rel.startswith("TMP/") else root / rel
    im = Image.open(path).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=78, optimize=True)
    return f'<img alt="" src="data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}">'


def section(name: str) -> str:
    text = (root / "harness" / f"page-{name}.html").read_text(encoding="utf-8")
    return re.sub(r"\{\{IMG:([^|}]+)\|(\d+)\}\}", img, text)


html = page.read_text(encoding="utf-8")
for marker, name in (("SHORT", "short"), ("REST", "rest")):
    block = f"<!--{marker}-->\n{section(name)}\n<!--/{marker}-->"
    pattern = re.compile(rf"<!--{marker}-->.*?<!--/{marker}-->|<!--{marker}-->", re.S)
    html, n = pattern.subn(lambda _, block=block: block, html, count=1)
    assert n == 1, marker
page.write_text(html, encoding="utf-8", newline="\n")
print("bytes", page.stat().st_size)
