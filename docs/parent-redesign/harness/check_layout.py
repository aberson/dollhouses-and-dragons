"""Measure the parent Play screen on a newly started, empty loopback demo server."""

from __future__ import annotations

import argparse
import json
import re
import secrets
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright


def busy_evidence(page: Page, out: Path) -> bool:
    now = page.get_by_test_id("now-bar")
    overflow = now.evaluate("""bar => [bar, ...bar.children].some(
      box => box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1
    )""")
    text = page.locator("main").inner_text()
    old = [
        "npc |",
        "scene |",
        "s left",
        "Steering note",
        "NPCs",
        "Free play",
        "Adventure seed",
        "Prepare shelf pictures",
    ]
    symbols = page.locator("main :visible").evaluate_all("""nodes => nodes.some(node =>
      ["::before", "::after"].some(p => getComputedStyle(node, p).content.includes("?")))""")
    bad_text = [word for word in old if word in text]
    bare_question = symbols or bool(re.search(r"(?:^|\s)\?(?:\s|$)", text))
    editor = page.get_by_test_id("action-set-editor").bounding_box()
    assert editor and page.viewport_size
    send = page.get_by_test_id("show-action-set").bounding_box()
    assert send
    fits = all(
        box["x"] >= 0
        and box["y"] >= 0
        and box["x"] + box["width"] <= page.viewport_size["width"]
        and box["y"] + box["height"] <= page.viewport_size["height"]
        for box in [editor, send]
    )
    now_box = now.bounding_box()
    assert now_box
    now_fits = (
        now_box["y"] >= 0 and now_box["y"] + now_box["height"] <= page.viewport_size["height"]
    )
    passed = not overflow and not bad_text and not bare_question and fits and now_fits
    report = {
        "viewport": page.viewport_size,
        "page_height": page.evaluate("document.documentElement.scrollHeight"),
        "now_bar_overflows": overflow,
        "ask_fits_first_window": fits,
        "now_fits_first_window": now_fits,
        "bare_question_mark": bare_question,
        "obsolete_text": bad_text,
        "buttons": page.locator("button:visible, [role=tab]:visible").evaluate_all(
            "buttons => buttons.map(b => b.innerText.trim() || b.getAttribute('aria-label'))"
        ),
        "headings": page.get_by_role("heading").all_inner_texts(),
        "passed": passed,
    }
    (out / "busy.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return passed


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
    busy = "busy" in events
    for label, name in (("Child A", "Vimrel"), ("Child B", "Nuvrel")):
        player = {"label": label}
        if busy:
            player["character_name"] = name
        post(session + "/players", player, token)
    code = post("/api/auth/pairing-codes", {"seat": "p1"}, token)["code"]
    child = post("/api/auth/pair", {"code": code})["token"]
    post(session + "/start", {}, token)
    scene = {"op": "set_scene", "title": "Mavora"}
    if "picture-box" in events:
        scene["detail"] = "Silver lanterns glow along the path."
    post(session + "/state", scene, token)
    order = [{"kind": "seat", "id": "p1"}, {"kind": "seat", "id": "p2"}]
    post(session + "/encounter", {"op": "start", "order": order}, token)
    choices = (
        ["Hop across", "Follow the lights", "Ask a friend", "Look below"]
        if busy
        else ["Up", "Down"]
    )
    post(session + "/action-sets", {"prompt": "Which way?", "choices": choices}, token)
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

    if busy:
        other_code = post("/api/auth/pairing-codes", {"seat": "p2"}, token)["code"]
        other = post("/api/auth/pair", {"code": other_code})["token"]
        tablets = []
        for key in (child, other):
            tablet = page.context.new_page()
            tablet.set_viewport_size({"width": 820, "height": 1180})
            tablet.goto("/child")
            tablet.evaluate("(key) => sessionStorage.setItem('dnd.childToken', key)", key)
            tablet.reload()
            tablets.append(tablet)
        expect(page.locator(".device-chip[data-connected=true]")).to_have_count(2)
        post(session + "/state", {"op": "set_activity", "title": "Follow the glow"}, token)
        post(session + "/state", {"op": "add_npc", "name": "Wivlet"}, token)
        request_picture = session + "/images/request"
        post(request_picture, {}, token)
        page.get_by_role("button", name="Show the children").click(timeout=45_000)
        expect(page.locator(".picture-strip [aria-pressed=true] img")).to_be_visible()
        post(request_picture, {"description": "Silver mist drifts across Mavora."}, token)
        page.get_by_role("button", name="Keep for later").wait_for(timeout=45_000)
        response = page.request.put(
            "/api/settings",
            data={"drip_interval_s": 5, "suggestions_per_call": 2},
            headers={"X-Dnd-Token": token},
        )
        assert response.ok
        post(session + "/suggest-now", {}, token)
        page.get_by_role("article").nth(1).wait_for(timeout=45_000)
        page.get_by_role("region", name="Suggested question").wait_for(timeout=45_000)
        # Keep exactly two ideas even if the first automatic batch arrived during setup.
        while page.get_by_role("article").count() > 2:
            page.get_by_role("article").last.get_by_role("button", name="Throw away").click()
        page.get_by_role("button", name="Normal", exact=True).click()
        expect(page.get_by_role("button", name="Normal", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        post(request_picture, {"description": "Blue shadows below the arch."}, token)
        page.locator(".making-row").wait_for()
        expect(page.locator(".waiting-count")).to_have_text("4 waiting")
        expect(tablets[0].get_by_test_id("turn-banner")).to_contain_text("Your turn")
        page.evaluate("window.scrollTo(0, 0)")
        out.mkdir(parents=True, exist_ok=True)
        if "picture-box" in events:
            page.locator(".making-row").scroll_into_view_if_needed()
            page.screenshot(path=out / "tray-with-description.png")
            page.evaluate("window.scrollTo(0, 0)")
        else:
            page.screenshot(path=out / "parent-window.png")
            page.screenshot(path=out / "parent-full.png", full_page=True)
            tablets[0].screenshot(path=out / "child.png")
            return busy_evidence(page, out)

    if "device-open" in events:
        page.get_by_role("region", name="Suggested question").wait_for(timeout=45_000)
    dialog_box = None
    snapshots = {"initial": measure()}
    for event in events:
        if event == "busy":
            continue
        if event == "picture-box":
            page.get_by_test_id("picture-now").click()
            dialog = page.get_by_role("dialog", name="What should this picture show?")
            expect(dialog).to_contain_text("friendly children's storybook illustration")
            expect(dialog).to_be_in_viewport(ratio=1)
            dialog_box = dialog.bounding_box()
            out.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=out / "new-picture-box.png")
        elif event.startswith("idea-"):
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
            page.get_by_text("Prepare more pictures", exact=True).click()
            for title in titles:
                button = page.get_by_role("button", name=f"Approve {title} for tonight", exact=True)
                button.click(timeout=90_000)
            page.get_by_text("Prepare more pictures", exact=True).click()
            strip = page.get_by_role("region", name="Picture shelf")
            expect(strip.get_by_role("button")).to_have_count(12)
            page.evaluate("window.scrollTo(0, 0)")
        elif event == "making":
            page.get_by_test_id("picture-now").click()
            page.get_by_role("button", name="Make the picture").click()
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
    if dialog_box:
        evidence["picture_box"] = dialog_box
    (out / "layout.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=1366)
    parser.add_argument("--height", type=int, default=800)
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
            context = browser.new_context(
                base_url=f"http://127.0.0.1:{args.port}",
                viewport={"width": args.width, "height": args.height},
            )
            page = context.new_page()
            passed = check_layout(
                page, args.watch or ['[data-testid="show-action-set"]'], args.events, args.out
            )
        finally:
            browser.close()
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
