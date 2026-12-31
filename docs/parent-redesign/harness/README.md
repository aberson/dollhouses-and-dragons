# Walk-through harness

Tools for walking the parent and child pages as a user would, without spending subscription calls
and without touching the real `data` folder.

## Start a demo server

From the repository root (the built frontend in `frontend/dist` is served by the backend):

    uv run python docs/parent-redesign/harness/serve_demo.py --port <port> --data <scratch folder>

A fresh scratch folder means a first run (no PIN yet). Real: every route, page, WebSocket, approval
gate, storage and auth path. Canned: suggestions (rotating invented batches, about 2 s each),
the end-of-session summary, pictures (fake picture maker, about 8 s each; the real tool takes
about 50 s). The microphone is off. Feed speech with:

    POST /api/sessions/{sid}/transcript/replay   {"campaign_id": "...", "text": "..."}

(parent token in the `X-Dnd-Token` header; loopback only).

## Drive the pages

Playwright for Python with the installed Chrome:

    uv run --with playwright python <your script>.py

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        parent = browser.new_context(viewport={"width": 1366, "height": 800}).new_page()
        child_a = browser.new_context(viewport={"width": 820, "height": 1180}).new_page()  # tablet
        parent.goto("http://127.0.0.1:<port>/parent")
        child_a.goto("http://127.0.0.1:<port>/child")

Notes:

- One browser context per device (parent, Child A, Child B) so each keeps its own storage.
- The parent token lives in sessionStorage: a new context means signing in again. Keep one script
  per workflow, or one long script, so a context stays open across the steps that need it.
- `page.inner_text("main")` gives the words on the screen; `page.screenshot(path=..., full_page=True)`
  gives the picture. Read your own screenshots.
- Set `PYTHONIOENCODING=utf-8` when printing page text on Windows.
- Stop your servers when you finish (PowerShell):
  `Get-NetTCPConnection -LocalPort <port> -State Listen | % { Stop-Process -Id $_.OwningProcess -Force }`

## Check Play layout

Build the frontend, then start a demo server with a fresh empty scratch folder. From the repository
root run the following against that server. The check sets up the parent PIN and two seats, starts
play, and records browser measurements across arrivals and overlays.

    uv run --with playwright python docs/parent-redesign/harness/check_layout.py --port 8471 --out docs/parent-redesign/evidence/step-20/

Repeat `--watch` with a CSS selector to measure additional elements. Pass `--events` followed by
event names to select a sequence. The command writes `layout.json` and exits nonzero on movement.

For Step 32a, use a fresh demo server for each run. Use the default eight-second picture delay
for the busy capture so the making row remains visible during the screenshots.

    uv run --with playwright python docs/parent-redesign/harness/check_layout.py --port 8471 --events busy --out docs/parent-redesign/evidence/step-32a/

The busy check opens two paired child pages, shows an approved picture, and records the parent
window, full page and one tablet alongside `busy.json`. For the movement checks use
`--watch "[data-testid=show-action-set]" --watch "[data-testid=now-bar]"` and
`--events device-open device-close idea-1 idea-2 idea-3 dismiss twelve-pictures making ready notice tab settings end`.
Write the desktop run to `step-32a/desktop`. Repeat with `--width 820 --height 1180` and
`--out docs/parent-redesign/evidence/step-32a/tablet`.
