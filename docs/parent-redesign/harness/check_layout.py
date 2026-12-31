"""Measure the parent Play screen on a newly started, empty loopback demo server."""

from __future__ import annotations

import argparse
import json
import secrets
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright


def check_layout(page: Page, selectors: list[str], events: list[str], out: Path) -> bool:
    def post(path: str, body: dict, token: str | None = None) -> dict:
        headers = {"X-Dnd-Token": token} if token else {}
        response = page.request.post(path, data=body, headers=headers)
        assert response.ok, (path, response.status)
        return response.json()

    pin = str(secrets.randbelow(90_000_000) + 10_000_000)
    token = post("/api/auth/pin/setup", {"pin": pin})["token"]
    cid = post("/api/campaigns", {"name": "Zulven"}, token)["id"]
    options = {"whisper": True, "players": 2, "view_mode": "per-child"}
    sid = post(f"/api/campaigns/{cid}/sessions", {"name": "Session 1", "options": options}, token)[
        "id"
    ]
    session = f"/api/sessions/{sid}"
    for label in ("Child A", "Child B"):
        post(session + "/players", {"label": label}, token)
    code = post("/api/auth/pairing-codes", {"seat": "p1"}, token)["code"]
    child = post("/api/auth/pair", {"code": code})["token"]
    post(session + "/start", {}, token)
    post(session + "/state", {"op": "set_scene", "title": "Mavora"}, token)
    order = [{"kind": "seat", "id": "p1"}, {"kind": "seat", "id": "p2"}]
    post(session + "/encounter", {"op": "start", "order": order}, token)
    post(session + "/action-sets", {"prompt": "Which way?", "choices": ["Up", "Down"]}, token)
    view = page.request.get("/api/child/view", headers={"X-Dnd-Token": child}).json()
    post("/api/child/pick", {"action_set_id": view["action_set"]["id"], "choice_index": 0}, child)
    page.goto("/parent")
    page.evaluate("(token) => sessionStorage.setItem('dnd.parentToken', token)", token)
    page.reload()
    page.get_by_test_id("play-page").wait_for()
    controls = page.get_by_role("region", name="Play controls")

    def measure() -> dict:
        page.evaluate(
            "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        boxes = {}
        for selector in selectors:
            element = page.locator(selector)
            expect(element).to_be_visible()
            box = element.bounding_box()
            assert box is not None
            boxes[selector] = box
        return boxes

    if "device-open" in events:
        page.get_by_role("region", name="Suggested question").wait_for(timeout=45_000)
    snapshots = {"initial": measure()}
    for event in events:
        if event.startswith("idea-"):
            count = int(event.split("-")[1])
            if count == 1:
                response = page.request.put(
                    "/api/settings",
                    data={"drip_interval_s": 5, "suggestions_per_call": 4},
                    headers={"X-Dnd-Token": token},
                )
                assert response.ok
                post(session + "/suggest-now", {}, token)
            page.get_by_role("article").nth(count - 1).wait_for(timeout=45_000)
        elif event == "dismiss":
            first = page.get_by_role("article").first
            title = first.get_attribute("aria-label")
            first.get_by_role("button", name="Throw away").click()
            expect(page.get_by_role("article", name=title, exact=True)).to_have_count(0)
            page.evaluate("window.scrollTo(0, 0)")
        elif event == "suggestion":
            post(session + "/suggest-now", {}, token)
            page.get_by_role("article").first.wait_for(timeout=45_000)
        elif event == "twelve-pictures":
            shelf = f"/api/campaigns/{cid}/shelf"
            titles = [f"Rilvor {letter}" for letter in "ABCDEFGHIJKL"]
            post(shelf + "/pregenerate", {"titles": titles}, token)
            for title in titles:
                button = page.get_by_role("button", name=f"Approve {title} for shelf", exact=True)
                button.click(timeout=90_000)
            strip = page.get_by_role("region", name="Picture shelf")
            expect(strip.get_by_role("button")).to_have_count(12)
            page.evaluate("window.scrollTo(0, 0)")
        elif event == "making":
            page.get_by_test_id("picture-now").click()
            page.locator('[data-testid^="making-job-"]').first.wait_for()
            page.evaluate("window.scrollTo(0, 0)")
        elif event == "ready":
            page.locator('[data-testid^="approve-img-"]').first.wait_for(timeout=45_000)
        elif event == "picture":
            post(session + "/images/request", {}, token)
            page.locator('[data-testid^="approve-img-"]').first.wait_for(timeout=45_000)
        elif event == "notice":
            response = page.request.put(
                "/api/settings", data={"mic_paused": True}, headers={"X-Dnd-Token": token}
            )
            assert response.ok
            page.get_by_test_id("notice").filter(has_text="Not listening").first.wait_for()
        elif event == "tab":
            tab = page.get_by_role("tab", name="What I heard")
            tab.click()
            expect(tab).to_have_attribute("aria-selected", "true")
            # Clicking a tab below the viewport scrolls the document. Compare document
            # geometry at the same scroll position used for the initial measurement.
            page.evaluate("window.scrollTo(0, 0)")
        elif event == "device-open":
            controls.get_by_role("button", name="Child A", exact=True).click()
            page.get_by_role("dialog", name="Child A tablet").wait_for()
        elif event == "device-close":
            dialog = page.get_by_role("dialog", name="Child A tablet")
            dialog.get_by_role("button", name="Close").click()
            expect(dialog).to_have_count(0)
        elif event == "settings":
            controls.get_by_role("button", name="Settings", exact=True).click()
            page.get_by_role("dialog", name="Settings").wait_for()
        elif event == "end":
            controls.get_by_role("button", name="End session", exact=True).click()
            page.get_by_role("button", name="Keep playing").wait_for()
        else:
            raise ValueError(f"unknown event: {event}")
        snapshots[event] = measure()

    passed = all(boxes == snapshots["initial"] for boxes in snapshots.values())
    out.mkdir(parents=True, exist_ok=True)
    evidence = {"viewport": page.viewport_size, "passed": passed, "positions": snapshots}
    (out / "layout.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--watch", action="append", help="CSS selector to measure; repeatable")
    parser.add_argument(
        "--events", nargs="+", default=["suggestion", "picture", "notice", "settings", "end"]
    )
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(
                base_url=f"http://127.0.0.1:{args.port}", viewport={"width": 1366, "height": 800}
            )
            passed = check_layout(
                page, args.watch or ['[data-testid="show-action-set"]'], args.events, args.out
            )
        finally:
            browser.close()
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
