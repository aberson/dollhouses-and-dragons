"""Walk the parent screens on a fresh loopback serve_demo.py instance."""

from __future__ import annotations

import argparse
import json
import re
import secrets
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright


def inspect(page: Page, out: Path, name: str, button: str | None = None) -> dict:
    page.evaluate("window.scrollTo(0, 0)")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    report = page.evaluate("""() => ({
        viewport: [innerWidth, innerHeight],
        page_height: document.documentElement.scrollHeight,
        horizontal_overflow: document.documentElement.scrollWidth > innerWidth
    })""")
    report["headings"] = page.get_by_role("heading").all_inner_texts()
    report["buttons"] = page.get_by_role("button").all_inner_texts()
    report["main_button"] = button
    report["main_button_inside_window"] = None
    if button:
        box = page.get_by_role("button", name=button, exact=True).bounding_box()
        assert box
        w, h = report["viewport"]
        report["main_button_inside_window"] = (
            0 <= box["x"] <= w - box["width"] and 0 <= box["y"] <= h - box["height"]
        )
    old = r"\bp[12]:|\bwhisper\b|\bshelf\b|steering note"
    report["obsolete_text"] = re.findall(old, page.locator("body").inner_text(), re.I)
    for idea in page.get_by_role("article").filter(has_text="Name idea").all_inner_texts():
        report["obsolete_text"] += re.findall(r"\b\d+\s*(?:s|secs?|seconds?)\b", idea, re.I)
    for full, label in [(False, "window"), (True, "full")]:
        page.screenshot(path=out / f"{name}-{label}.png", full_page=full)
    return report


def walk(page: Page, out: Path, settings_only: bool = False) -> bool:
    pages = {}
    positions = {}
    get = page.get_by_test_id

    def record(name: str, button: str | None = None):
        if settings_only and name != "settings":
            return
        pages[name] = inspect(page, out, name, button)

    def measure(event: str):
        page.evaluate(
            "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        positions[event] = get("start-session").bounding_box()
        assert positions[event]

    page.goto("/parent")
    get("pin-setup").wait_for()
    record("pin-setup")
    pin = str(secrets.randbelow(90_000_000) + 10_000_000)
    get("pin-setup-pin-input").fill(pin)
    get("pin-setup-confirm-input").fill(pin)
    get("pin-setup-submit").click()
    get("campaign-list").wait_for(state="attached")
    page.get_by_role("button", name="Sign out").click()
    get("pin-login").wait_for()
    record("sign-in")
    get("pin-login-pin-input").fill(pin)
    get("pin-login-submit").click()
    get("campaign-list").wait_for(state="attached")
    record("campaign-empty", "Create session")
    get("new-campaign-input").fill("Vellora")
    page.get_by_role("button", name="Create campaign").click()
    expect(get("create-session")).to_be_enabled()
    record("campaign-selected", "Create session")
    page.get_by_text("More options", exact=True).click()
    record("more-options", "Create session")
    page.get_by_text("More options", exact=True).click()
    get("create-session").click()
    get("lobby-page").wait_for()
    record("lobby-empty", "Start")
    measure("empty")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Save settings").wait_for()
    expect(page.get_by_role("textbox", name="Picture style")).to_be_visible()
    rules = page.get_by_role("group", name="Picture style").get_by_role("checkbox")
    expect(rules).to_have_count(3)
    for rule in rules.all():
        expect(rule).to_be_checked()
        expect(rule.locator("..")).to_be_in_viewport(ratio=1)
    record("settings", "Start")
    if settings_only:
        report = pages["settings"]
        report["rules_visible_and_checked"] = rules.evaluate_all(
            "inputs => inputs.map(input => input.labels[0].innerText.trim())"
        )
        (out / "settings.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return report["viewport"] == [1366, 800] and not report["horizontal_overflow"]
    page.get_by_role("button", name="Close settings").click()
    for i, (label, character) in enumerate([("Child A", "Vimrel"), ("Child B", "")], 1):
        get("player-label-input").fill(label)
        get("player-character-input").fill(character)
        get("add-player").click()
        get(f"player-card-p{i}").wait_for()
        measure(f"player-{i}")

    page.get_by_role("button", name="Give me an idea").click()
    page.get_by_text("Name idea", exact=True).first.wait_for(timeout=45_000)
    measure("name-idea")
    page.get_by_role("button", name="Make avatar").click()
    card = get("player-card-p1")
    before = card.bounding_box()
    page.get_by_alt_text("Avatar waiting for approval").wait_for(timeout=45_000)
    after = card.bounding_box()
    assert before and after
    avatar_heights = [before["height"], after["height"]]
    measure("avatar-preview")
    page.get_by_role("button", name="Approve avatar").click()
    page.get_by_alt_text("Approved avatar").wait_for()
    measure("avatar-approved")
    get("pairing-p1").get_by_role("button", name="Show code").click()
    get("code-p1").wait_for()
    measure("code-p1")
    child = page.context.browser.new_page(base_url=page.url.rsplit("/", 1)[0])
    try:
        child.goto("/child")
        child.get_by_test_id("pair-code-input").fill(get("code-p1").inner_text())
        child.get_by_test_id("pair-submit").click()
        expect(get("pairing-state-p1")).to_have_text("Connected")
        page.reload()
        expect(get("pairing-state-p1")).to_have_text("Connected")
        get("pairing-p2").get_by_role("button", name="Show code").click()
        get("code-p2").wait_for()
        measure("code-p2")
        record("lobby-ready", "Start")
        page.set_viewport_size({"width": 820, "height": 1180})
        record("lobby-tablet", "Start")
        page.set_viewport_size({"width": 1366, "height": 800})
        get("start-session").click()
        get("play-page").wait_for()
        record("play")
        page.get_by_role("button", name="End session", exact=True).click()
        page.get_by_role("button", name="End the session").click()
        page.get_by_role("heading", name="Session ended").wait_for()
        record("session-ended")
    finally:
        child.close()

    passed = (
        all(not row["obsolete_text"] and not row["horizontal_overflow"] for row in pages.values())
        and all(row["main_button_inside_window"] is not False for row in pages.values())
        and all(box == positions["empty"] for box in positions.values())
        and avatar_heights[0] == avatar_heights[1]
    )
    report = {
        "passed": passed,
        "pages": pages,
        "start": positions,
        "avatar_heights": avatar_heights,
    }
    (out / "setup-lobby.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--settings-only", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        try:
            page = browser.new_page(
                base_url=f"http://127.0.0.1:{args.port}", viewport={"width": 1366, "height": 800}
            )
            passed = walk(page, args.out, args.settings_only)
        finally:
            browser.close()
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
