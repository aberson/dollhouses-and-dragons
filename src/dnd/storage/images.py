"""Picture storage: magic-byte check, decode with a size guard, downscale, JPEG, hash naming.

Primitives adapted from the toybox project (MIT, same author), ``storage/images.py``: the
magic-byte check, hash naming and staging then atomic rename (toybox's database lookup is not
copied). Added here: the pixel-count guard, downscaling to JPEG and the session layout.

A provider's file goes through :func:`store_picture`:

1. at most :data:`dnd.config.MAX_SOURCE_IMAGE_BYTES` are read; the first bytes must be a PNG,
   JPEG or WebP signature (the file name and extension are never trusted);
2. Pillow opens it lazily and the header's pixel count must be at most
   :data:`dnd.config.MAX_SOURCE_IMAGE_PIXELS` before any pixel is decoded (decompression-bomb
   guard), and the decoded format must match the signature;
3. it is downscaled to at most ``max_edge`` pixels on the long side, flattened onto white when
   it has transparency, and encoded as JPEG (quality 85);
4. the JPEG's SHA-256 names it ``img-<first 12 hex>.jpg``; it is written to a staging name in the
   session's ``images/`` folder, flushed, and renamed into place. An identical picture already
   stored is kept as it is.

The source file is deleted in every case (only the downscaled file is kept); a refused file is
deleted too. Staging names start with :data:`STAGING_PREFIX`; :func:`sweep_staging` removes
leftovers (by exact path) at startup.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import logging
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Final

from PIL import Image, UnidentifiedImageError

from dnd.config import (
    IMAGE_JPEG_QUALITY,
    MAX_SOURCE_IMAGE_BYTES,
    MAX_SOURCE_IMAGE_PIXELS,
    READ_RETRY_DELAYS_S,
    SCENE_IMAGE_MAX_EDGE,
)
from dnd.storage.paths import IMAGE_ID_RE

log = logging.getLogger(__name__)

STAGING_PREFIX: Final = ".staging-"
STAGING_SUFFIX: Final = ".part"
# Sniffed type -> the Pillow format name the decoded file must report.
PILLOW_FORMATS: Final = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}
_REPLACE_ATTEMPTS: Final = 5
_REPLACE_RETRY_S: Final = 0.05


class BadPictureError(Exception):
    """The provider's file is not an acceptable picture. ``reason`` is a short stable word."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def sniff_image_type(head: bytes) -> str | None:
    """``png``, ``jpeg`` or ``webp`` from the leading magic bytes, else ``None``."""
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def image_id_for(jpeg: bytes) -> str:
    """``img-`` + the first 12 hex characters of the SHA-256 of the stored bytes + ``.jpg``."""
    image_id = f"img-{hashlib.sha256(jpeg).hexdigest()[:12]}.jpg"
    assert IMAGE_ID_RE.fullmatch(image_id)
    return image_id


def _denied_details(path: Path) -> str:
    if sys.platform != "win32":
        owner = path.stat().st_uid == os.geteuid()
        return f"current account owns file={owner}; read access={os.access(path, os.R_OK)}"

    # ACL entries are ordered by precedence. Check the single ReadData right for this
    # token. A missing match leaves access undetermined. Only flags leave the subprocess.
    script = (
        "$ErrorActionPreference='Stop'; $id=[Security.Principal.WindowsIdentity]::GetCurrent(); "
        "$sid=[Security.Principal.SecurityIdentifier]; "
        "$acl=Get-Acl -LiteralPath $env:DND_DIAGNOSTIC_FILE; "
        "$owner=$acl.GetOwner($sid) -eq $id.User; $read='undetermined'; "
        "foreach($r in $acl.GetAccessRules($true,$true,$sid)){ "
        "if(($r.PropagationFlags -band 2) -or -not ($r.FileSystemRights -band 1)){continue}; "
        "$ownerRule=$owner -and $r.IdentityReference.Value -eq 'S-1-3-4'; "
        "if($ownerRule -or $r.IdentityReference -eq $id.User -or "
        "$id.Groups.Contains($r.IdentityReference)){ "
        "$read=$r.AccessControlType -eq 'Allow'; break }}; "
        "Write-Output $owner; Write-Output $read"
    )
    owner_text = read_text = "not determined"
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "DND_DIAGNOSTIC_FILE": str(path)},
            capture_output=True,
            text=True,
            errors="replace",
            timeout=2,
            check=False,
        )
        flags = result.stdout.strip().lower().splitlines()
        if result.returncode == 0 and len(flags) == 2:
            labels = {"true": "yes", "false": "no"}
            owner_text = labels.get(flags[0], "not determined")
            read_text = labels.get(flags[1], "not determined")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return f"current account owns file={owner_text}; read access={read_text}"


class PictureReadDenied(PermissionError):
    """A bounded read failure with a job-relative filename and privacy-safe diagnostics."""


def denied_message(exc: PermissionError) -> str:
    return str(exc) if isinstance(exc, PictureReadDenied) else "picture file access denied"


def read_picture_bytes(path: Path, size: int) -> bytes:
    """A tool or scanner can briefly keep a newly generated file open exclusively."""
    waited = 0.0
    delays = READ_RETRY_DELAYS_S
    for attempt in range(len(delays) + 1):
        try:
            with path.open("rb") as handle:
                return handle.read(size)
        except PermissionError as exc:
            if attempt == len(delays):
                raise PictureReadDenied(
                    f"{path.name}: denied after {waited:g}s; {_denied_details(path)}"
                ) from exc
            delay = delays[attempt]
            time.sleep(delay)
            waited += delay
    raise AssertionError("unreachable")


def _read_capped(source: Path) -> bytes:
    data = read_picture_bytes(source, MAX_SOURCE_IMAGE_BYTES + 1)
    if len(data) > MAX_SOURCE_IMAGE_BYTES:
        raise BadPictureError("too_large", f"the picture is over {MAX_SOURCE_IMAGE_BYTES} bytes")
    return data


def downscale_to_jpeg(data: bytes, *, max_edge: int = SCENE_IMAGE_MAX_EDGE) -> bytes:
    """Check, decode, downscale and encode ``data`` (a PNG, JPEG or WebP) as JPEG bytes."""
    if max_edge < 1:
        raise ValueError("max_edge must be positive")
    kind = sniff_image_type(data[:16])
    if kind is None:
        raise BadPictureError("not_a_picture", "the file is not a PNG, JPEG or WebP picture")
    try:
        with Image.open(io.BytesIO(data), formats=[PILLOW_FORMATS[kind]]) as opened:
            width, height = opened.size
            if width < 1 or height < 1 or width * height > MAX_SOURCE_IMAGE_PIXELS:
                raise BadPictureError(
                    "too_many_pixels", f"the picture is {width}x{height}, over the pixel limit"
                )
            if opened.format != PILLOW_FORMATS[kind]:
                raise BadPictureError("not_a_picture", "the picture's contents do not match")
            opened.load()
            picture: Image.Image = opened
            if picture.mode in ("RGBA", "LA") or "transparency" in picture.info:
                rgba = picture.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
                picture = flat
            elif picture.mode != "RGB":
                picture = picture.convert("RGB")
            else:
                picture = picture.copy()
            picture.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            picture.save(out, format="JPEG", quality=IMAGE_JPEG_QUALITY, optimize=True)
            return out.getvalue()
    except BadPictureError:
        raise
    except Image.DecompressionBombError as exc:
        raise BadPictureError("too_many_pixels", f"the picture is too large: {exc}") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise BadPictureError("not_a_picture", f"the picture could not be read: {exc}") from exc


def _replace_with_retry(src: Path, dst: Path) -> None:
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_RETRY_S)


def write_picture(images_dir: Path, jpeg: bytes) -> str:
    """Store JPEG bytes under their hash name (staging, then rename); returns the image id."""
    image_id = image_id_for(jpeg)
    images_dir.mkdir(parents=True, exist_ok=True)
    final = images_dir / image_id
    staging = images_dir / f"{STAGING_PREFIX}{secrets.token_hex(8)}{STAGING_SUFFIX}"
    try:
        with staging.open("xb") as handle:
            handle.write(jpeg)
            handle.flush()
            os.fsync(handle.fileno())
        if final.is_file() and final.read_bytes() == jpeg:
            return image_id  # the same picture is already stored; keep it untouched
        _replace_with_retry(staging, final)
    finally:
        with contextlib.suppress(FileNotFoundError):
            staging.unlink()
    return image_id


def store_picture(source: Path, images_dir: Path, *, max_edge: int = SCENE_IMAGE_MAX_EDGE) -> str:
    """Check, downscale and store the provider's file; the source is always deleted.

    Raises :class:`BadPictureError` when the file is refused.
    """
    try:
        data = _read_capped(source)
        jpeg = downscale_to_jpeg(data, max_edge=max_edge)
        return write_picture(images_dir, jpeg)
    finally:
        with contextlib.suppress(FileNotFoundError, PermissionError):
            source.unlink()


def delete_picture(images_dir: Path, image_id: str) -> bool:
    """Delete one stored picture by its exact name; returns whether a file was removed."""
    if not IMAGE_ID_RE.fullmatch(image_id):
        raise ValueError("not an image id")
    try:
        (images_dir / image_id).unlink()
    except FileNotFoundError:
        return False
    return True


def sweep_staging(images_dir: Path) -> int:
    """Remove leftover staging files (by exact path) from a session's ``images/`` folder."""
    if not images_dir.is_dir():
        return 0
    removed = 0
    for entry in images_dir.iterdir():
        name = entry.name
        if not (name.startswith(STAGING_PREFIX) and name.endswith(STAGING_SUFFIX)):
            continue
        if entry.is_symlink() or not entry.is_file():
            continue
        try:
            entry.unlink()
            removed += 1
        except OSError as exc:
            log.warning("could not remove staging file %s: %s", entry, exc)
    return removed


__all__ = [
    "PILLOW_FORMATS",
    "STAGING_PREFIX",
    "STAGING_SUFFIX",
    "BadPictureError",
    "delete_picture",
    "downscale_to_jpeg",
    "image_id_for",
    "sniff_image_type",
    "store_picture",
    "sweep_staging",
    "write_picture",
]
