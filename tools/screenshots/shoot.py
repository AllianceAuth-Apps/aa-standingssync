"""Take the screenshots defined in pages.py. Started by run.sh."""

import json
import os
from pathlib import Path

from pages import get_pages
from playwright.sync_api import sync_playwright

BASE_URL = os.environ["SHOT_URL"]
OUT = Path(os.environ["SHOT_OUT"])
WIDTH = 1536
BOTTOM = """() => Math.max(...[...document.querySelectorAll('.nav-padding .card')]
    .map(e => e.getBoundingClientRect().bottom))"""

session = json.loads((Path(os.environ["SHOT_DIR"]) / "session.json").read_text())
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    context = browser.new_context(
        viewport={"width": WIDTH, "height": 1600},
        device_scale_factor=1.25,
        color_scheme="dark",
    )
    context.add_cookies(
        [{"name": session["name"], "value": session["key"], "url": BASE_URL}]
    )
    page = context.new_page()
    page.on("requestfailed", lambda r: print("FAILED", r.url))
    page.on("response", lambda r: r.status >= 400 and print(r.status, r.url))
    page.on("pageerror", lambda e: print("JS ERROR", e))
    for name, path, prepare in get_pages(session):
        response = page.goto(f"{BASE_URL}{path}", wait_until="networkidle")
        print(name, response.status, page.title())
        toggle = page.locator("a.navbar-brand[data-bs-target='#sidebar']")
        if toggle.count():  # collapse the sidebar
            toggle.click()
            page.wait_for_timeout(700)
        if prepare:
            prepare(page)
        page.evaluate("document.activeElement.blur()")
        page.mouse.move(0, 0)
        page.wait_for_timeout(400)
        height = page.evaluate(BOTTOM) + 24
        page.screenshot(
            path=OUT / f"{name}.png",
            clip={"x": 0, "y": 0, "width": WIDTH, "height": height},
        )
    browser.close()
