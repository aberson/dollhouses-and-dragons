"""The FastAPI app serves the built frontend (``frontend/dist``) with a page fallback (C12)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dnd.config import DEFAULT_FRONTEND_DIST, Settings
from helpers import local_client, make_app

INDEX = '<!doctype html><html><body><div id="root"></div>APP-PAGE-MARKER</body></html>'
ASSET = "console.log('asset-marker');"
SECRET = "SECRET-OUTSIDE-DIST"


@pytest.fixture
def built_dist(frontend_dist: Path) -> Path:
    (frontend_dist / "assets").mkdir(parents=True)
    (frontend_dist / "index.html").write_text(INDEX, encoding="utf-8")
    (frontend_dist / "assets" / "index-abc123.js").write_text(ASSET, encoding="utf-8")
    # Files a traversal would try to reach: next to dist, and in dist but outside assets.
    (frontend_dist.parent / "secret.txt").write_text(SECRET, encoding="utf-8")
    (frontend_dist / "private.txt").write_text(SECRET, encoding="utf-8")
    return frontend_dist


@pytest.fixture
def web(
    built_dist: Path, settings: Settings, fake_clock: Callable[[], str]
) -> Iterator[TestClient]:
    with local_client(make_app(settings, fake_clock)) as test_client:
        yield test_client


def _err(response: Any) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"}
    return response.status_code, body["error"]["code"]


@pytest.mark.parametrize(
    "path",
    ["/parent", "/child", "/parent/", "/child/", "/parent/lobby/p1", "/child/anything/at/all", "/"],
)
def test_c12_pages_return_the_app_page(web: TestClient, path: str) -> None:
    response = web.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == INDEX
    assert response.headers["cache-control"] == "no-cache"


def test_c12_pages_need_no_token(web: TestClient) -> None:
    assert "X-Dnd-Token" not in web.headers
    assert web.get("/parent").status_code == 200


def test_c12_built_assets_are_served(web: TestClient) -> None:
    response = web.get("/assets/index-abc123.js")
    assert response.status_code == 200
    assert response.text == ASSET
    assert _err(web.get("/assets/missing.js")) == (404, "not_found")
    assert _err(web.get("/assets/")) == (404, "not_found")


@pytest.mark.parametrize(
    "path", ["/api/nothing", "/api/campaigns/adventure-1/unknown", "/api/", "/api/parent"]
)
def test_c12_unknown_api_path_is_json_404_never_the_page(web: TestClient, path: str) -> None:
    response = web.get(path)
    assert _err(response) == (404, "not_found")
    assert "APP-PAGE-MARKER" not in response.text


def test_c12_unknown_api_post_is_json_not_the_page(web: TestClient) -> None:
    response = web.post("/api/nothing", json={})
    assert _err(response) == (404, "not_found")


# One form per refusal rule; each reaches the asset handler (none is normalized away first).
@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/assets/..%2F..%2Fsecret.txt", "path_outside_data"),  # encoded ..
        ("/assets/..%5Cprivate.txt", "path_outside_data"),  # encoded backslash
        ("/assets/C:%2FWindows%2Fwin.ini", "path_outside_data"),  # drive path
        ("/assets/%2Fetc%2Fpasswd", "path_outside_data"),  # absolute path
        ("/assets/%5C%5Cserver%5Cshare%5Cx", "path_outside_data"),  # UNC path
        ("/assets/a%00b", "path_outside_data"),  # NUL
        ("/assets/nul", "invalid_id"),  # Windows device name
    ],
)
def test_c12_paths_leaving_dist_are_refused(web: TestClient, path: str, code: str) -> None:
    response = web.get(path)
    assert _err(response) == (400, code)
    assert SECRET not in response.text


@pytest.mark.parametrize(
    "path", ["/parent/..%2F..%2Fsecret.txt", "/child/%2e%2e/%2e%2e/secret.txt", "/private.txt"]
)
def test_c12_page_routes_never_serve_other_files(web: TestClient, path: str) -> None:
    response = web.get(path)
    assert SECRET not in response.text


def test_c12_symlink_out_of_assets_is_refused(web: TestClient, built_dist: Path) -> None:
    link = built_dist / "assets" / "escape"
    try:
        link.symlink_to(built_dist.parent, target_is_directory=True)
    except OSError:
        try:
            import _winapi

            _winapi.CreateJunction(str(built_dist.parent), str(link))  # type: ignore[attr-defined]
        except (ImportError, AttributeError, OSError):
            pytest.skip("creating symlinks or junctions is not permitted here")
    response = web.get("/assets/escape/secret.txt")
    assert response.status_code in (400, 404)
    assert SECRET not in response.text


def test_c12_missing_dist_still_starts_and_pages_are_clear_404(
    settings: Settings, fake_clock: Callable[[], str], frontend_dist: Path
) -> None:
    assert not frontend_dist.exists()
    with local_client(make_app(settings, fake_clock), client=("127.0.0.1", 1)) as test_client:
        for path in ("/parent", "/child", "/child/x", "/", "/assets/index.js"):
            status, code = _err(test_client.get(path))
            assert (status, code) == (404, "frontend_not_built"), path
            assert "npm run build" in test_client.get(path).json()["error"]["message"]
        # The API still works.
        assert test_client.get("/api/auth/status").json() == {"pin_set": False}


@pytest.mark.skipif(
    not (DEFAULT_FRONTEND_DIST / "index.html").is_file(),
    reason="frontend/dist is not built (run npm run build in frontend/)",
)
def test_c12_real_built_frontend_is_served(data_dir: Path, fake_clock: Callable[[], str]) -> None:
    settings = Settings(data_dir=data_dir, frontend_dist=DEFAULT_FRONTEND_DIST)
    with local_client(make_app(settings, fake_clock)) as test_client:
        page = test_client.get("/parent")
        assert page.status_code == 200
        assert '<div id="root">' in page.text
        assert test_client.get("/child").text == page.text
        asset = next((DEFAULT_FRONTEND_DIST / "assets").glob("*.js"))
        assert test_client.get(f"/assets/{asset.name}").status_code == 200
