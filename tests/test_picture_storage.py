"""``storage/images.py``: magic bytes, decompression-bomb guard, downscale, JPEG, hash names."""

from __future__ import annotations

import hashlib
import io
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest
from PIL import Image

from dnd.storage.images import (
    STAGING_PREFIX,
    BadPictureError,
    delete_picture,
    sniff_image_type,
    store_picture,
)


def _save(path: Path, fmt: str, size: tuple[int, int] = (2000, 1000), mode: str = "RGB") -> Path:
    colour: tuple[int, ...] = (20, 200, 90, 128) if mode == "RGBA" else (20, 200, 90)
    Image.new(mode, size, colour).save(path, format=fmt)
    return path


@pytest.mark.parametrize(("fmt", "suffix"), [("PNG", "png"), ("JPEG", "jpg"), ("WEBP", "webp")])
def test_c5_png_jpeg_and_webp_are_stored_as_a_downscaled_jpeg(
    tmp_path: Path, fmt: str, suffix: str
) -> None:
    source = _save(tmp_path / f"in.{suffix}", fmt)
    images = tmp_path / "images"
    image_id = store_picture(source, images)
    stored = images / image_id
    data = stored.read_bytes()
    assert image_id == f"img-{hashlib.sha256(data).hexdigest()[:12]}.jpg"
    with Image.open(io.BytesIO(data)) as picture:
        assert picture.format == "JPEG" and picture.size == (1280, 640)
    assert not source.exists()  # only the downscaled file is kept
    assert [p.name for p in images.iterdir()] == [image_id]


def test_c5_transparency_is_flattened(tmp_path: Path) -> None:
    source = _save(tmp_path / "in.png", "PNG", (300, 200), "RGBA")
    image_id = store_picture(source, tmp_path / "images")
    with Image.open(tmp_path / "images" / image_id) as picture:
        assert picture.mode == "RGB"


@pytest.mark.parametrize(
    "content",
    [
        b"GIF89a" + b"\x00" * 100,
        b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
        b"MZ\x90\x00 an executable",
        b"",
        b"\x89PNG\r\n\x1a\n" + b"garbage after a PNG signature",
        b"RIFF\x00\x00\x00\x00WAVEnot webp",
    ],
)
def test_c5_anything_else_is_refused_and_deleted(tmp_path: Path, content: bytes) -> None:
    source = tmp_path / "picture.png"  # the name and extension are never trusted
    source.write_bytes(content)
    with pytest.raises(BadPictureError):
        store_picture(source, tmp_path / "images")
    assert not source.exists()
    images = tmp_path / "images"
    assert not images.exists() or list(images.iterdir()) == []


def test_c5_a_gif_renamed_png_is_refused(tmp_path: Path) -> None:
    source = _save(tmp_path / "picture.png", "GIF", (20, 20))
    assert sniff_image_type(source.read_bytes()[:16]) is None
    with pytest.raises(BadPictureError) as info:
        store_picture(source, tmp_path / "images")
    assert info.value.reason == "not_a_picture"


def _png_header_only(width: int, height: int) -> bytes:
    """A tiny PNG whose header claims ``width`` x ``height`` (a decompression bomb's shape)."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" * 64)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
@pytest.mark.parametrize(("width", "height"), [(10_000, 10_000), (50_000, 50_000)])
def test_c5_a_picture_over_the_pixel_limit_is_refused_before_decoding(
    tmp_path: Path, width: int, height: int
) -> None:
    source = tmp_path / "bomb.png"
    source.write_bytes(_png_header_only(width, height))
    with pytest.raises(BadPictureError) as info:
        store_picture(source, tmp_path / "images")
    assert info.value.reason == "too_many_pixels"
    assert not source.exists()


def test_c5_an_identical_picture_is_stored_once(tmp_path: Path) -> None:
    images = tmp_path / "images"
    first = store_picture(_save(tmp_path / "a.png", "PNG"), images)
    second = store_picture(_save(tmp_path / "b.png", "PNG"), images)
    assert first == second
    assert [p.name for p in images.iterdir()] == [first]


def test_c5_no_staging_file_is_left_when_the_rename_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dnd.storage.images as images_module

    def refuse(src: Path, dst: Path) -> None:
        raise PermissionError("locked")

    monkeypatch.setattr(images_module, "_replace_with_retry", refuse)
    images = tmp_path / "images"
    with pytest.raises(PermissionError):
        store_picture(_save(tmp_path / "a.png", "PNG"), images)
    assert [p for p in images.iterdir() if p.name.startswith(STAGING_PREFIX)] == []
    assert list(images.iterdir()) == []


def test_delete_picture_takes_only_an_image_id(tmp_path: Path) -> None:
    (tmp_path / "keep.txt").write_text("keep")
    with pytest.raises(ValueError):
        delete_picture(tmp_path, "../keep.txt")
    assert delete_picture(tmp_path, "img-0123456789ab.jpg") is False
    assert (tmp_path / "keep.txt").exists()


def test_c5_the_magic_bytes_are_checked_before_any_decoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dnd.storage.images as images_module

    opened: list[object] = []
    real_open = images_module.Image.open

    def spy(*args: object, **kwargs: object) -> object:
        opened.append(args)
        return real_open(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(images_module.Image, "open", spy)
    source = _save(tmp_path / "picture.png", "GIF", (20, 20))
    with pytest.raises(BadPictureError) as info:
        store_picture(source, tmp_path / "images")
    assert info.value.reason == "not_a_picture"
    assert opened == []  # refused on its signature, never handed to the decoder
    store_picture(_save(tmp_path / "ok.png", "PNG", (20, 20)), tmp_path / "images")
    assert len(opened) == 1


def test_c22_the_stored_jpeg_is_encoded_at_quality_85(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _save(tmp_path / "in.png", "PNG", size=(900, 600))
    saves: list[dict[str, object]] = []
    real_save = Image.Image.save

    def spy(self: Image.Image, fp: object, format: object = None, **params: object) -> None:
        saves.append({"format": format, **params})
        real_save(self, fp, format, **params)  # type: ignore[arg-type]

    monkeypatch.setattr(Image.Image, "save", spy)
    image_id = store_picture(source, tmp_path / "images")
    monkeypatch.undo()
    jpeg_saves = [call for call in saves if call["format"] == "JPEG"]
    assert len(jpeg_saves) == 1
    assert jpeg_saves[0]["quality"] == 85
    # The stored file's quantization tables are the quality-85 tables (independent of the spy).
    reference = io.BytesIO()
    Image.new("RGB", (16, 16), (1, 2, 3)).save(reference, format="JPEG", quality=85)
    other = io.BytesIO()
    Image.new("RGB", (16, 16), (1, 2, 3)).save(other, format="JPEG", quality=84)
    with (
        Image.open(tmp_path / "images" / image_id) as stored,
        Image.open(reference) as ref,
        Image.open(other) as near,
    ):
        stored_tables = stored.quantization  # type: ignore[attr-defined]
        assert stored_tables == ref.quantization  # type: ignore[attr-defined]
        assert stored_tables != near.quantization  # type: ignore[attr-defined]


def test_storing_a_temporarily_locked_output_retries_before_downscaling(tmp_path, monkeypatch):
    from dnd.storage import images

    source = _save(tmp_path / "picture.png", "PNG")
    waits = []
    monkeypatch.setattr(images, "time", type("Clock", (), {"sleep": waits.append}))
    original = Path.open

    def flaky(self, *args, **kwargs):
        if self == source and not waits:
            raise PermissionError("still copying")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky)
    image = store_picture(source, tmp_path / "images", max_edge=512)
    assert waits == [0.1]
    assert Image.open(tmp_path / "images" / image).size == (512, 256)


def test_untrusted_permission_error_text_is_not_logged():
    from dnd.storage.images import denied_message

    error = PermissionError("FixtureMachine/FixtureAccount")
    assert denied_message(error) == "picture file access denied"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file ACL semantics")
@pytest.mark.parametrize(
    ("rights", "expected"),
    [("FullControl", "yes"), ("ReadPermissions,ChangePermissions,Delete", "not determined")],
)
def test_windows_owner_rights_read_diagnostic(tmp_path: Path, rights: str, expected: str) -> None:
    from dnd.storage.images import _denied_details

    path = tmp_path / "portrait.jpg"
    path.write_bytes(b"fixture")
    # Give this temporary file an explicit OWNER RIGHTS rule independent of the temp
    # directory's inherited ACL. All changes are confined to the disposable file.
    script = (
        "$ErrorActionPreference='Stop'; $path=$env:DND_TEST_PORTRAIT; "
        "$acl=Get-Acl -LiteralPath $path; "
        "$acl.SetOwner([Security.Principal.WindowsIdentity]::GetCurrent().User); "
        "$acl.SetAccessRuleProtection($true,$false); "
        "$sid=[Security.Principal.SecurityIdentifier]::new('S-1-3-4'); "
        "$rights=$env:DND_TEST_RIGHTS; "
        "$rule=[Security.AccessControl.FileSystemAccessRule]::new($sid,$rights,'Allow'); "
        "$acl.SetAccessRule($rule); Set-Acl -LiteralPath $path -AclObject $acl"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, "DND_TEST_PORTRAIT": str(path), "DND_TEST_RIGHTS": rights},
        capture_output=True,
        check=True,
        timeout=10,
    )
    if expected == "yes":
        assert path.read_bytes() == b"fixture"
    assert _denied_details(path) == f"current account owns file=yes; read access={expected}"
