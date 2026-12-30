"""Campaign shelf of approved pictures. Metadata is published after the complete JPEG."""

from typing import Any

from dnd.storage.atomic import read_json, write_bytes_atomic, write_json_atomic
from dnd.storage.campaigns import read_campaign
from dnd.storage.paths import IMAGE_ID_RE, DataPaths


def save_picture(
    paths: DataPaths, cid: str, sid: str, image: str, title: str, created_at: str
) -> None:
    source = paths.image_file(cid, sid, image)
    picture = paths.shelf_file(cid, image)
    metadata = paths.shelf_file(cid, image, metadata=True)
    if (metadata.is_file() and picture.is_file()) or not source.is_file():
        return
    paths.shelf_dir(cid).mkdir(exist_ok=True)
    write_bytes_atomic(picture, source.read_bytes())
    write_json_atomic(metadata, {"shelf_id": image, "title": title, "created_at": created_at})


def on_shelf(paths: DataPaths, cid: str, image: str) -> bool:
    return (
        paths.shelf_file(cid, image, metadata=True).is_file()
        and paths.shelf_file(cid, image).is_file()
    )


def list_shelf(paths: DataPaths, cid: str) -> list[dict[str, Any]]:
    read_campaign(paths, cid)
    items = []
    for path in paths.shelf_dir(cid).glob("*.json"):
        image = path.stem + ".jpg"
        if IMAGE_ID_RE.fullmatch(image) and on_shelf(paths, cid, image):
            saved = read_json(paths.shelf_file(cid, image, metadata=True))
            items.append({**saved, "url": f"/api/files/{cid}/shelf/{image}"})
    return sorted(items, key=lambda item: (item["created_at"], item["shelf_id"]), reverse=True)
