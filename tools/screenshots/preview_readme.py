"""Render the README with the local images, to check it before the merge."""

from pathlib import Path

from markdown_it import MarkdownIt
from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / ".temp" / "screenshots"
IMAGES_URL = (
    "https://raw.githubusercontent.com/AllianceAuth-Apps/aa-standingssync/main/"
)
STYLE = """<meta charset="utf-8"><style>
body { max-width: 900px; margin: 30px auto; font: 16px/1.5 sans-serif }
img { max-width: 100% }
table { border-collapse: collapse }
td, th { border: 1px solid #ccc; padding: 6px 12px }
pre { background: #f4f4f4; padding: 12px }
h2 { border-bottom: 1px solid #ccc }
</style>"""

OUT.mkdir(parents=True, exist_ok=True)
text = (REPO / "README.md").read_text(encoding="utf-8")
html = MarkdownIt("commonmark", {"html": True}).enable("table").render(text)
html_file = OUT / "readme_preview.html"
html_file.write_text(
    STYLE + html.replace(IMAGES_URL, f"{REPO.as_uri()}/"), encoding="utf-8"
)
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1000, "height": 900})
    page.goto(html_file.as_uri(), wait_until="networkidle")
    broken = page.evaluate(
        "[...document.images].filter(i => !i.naturalWidth).map(i => i.src)"
    )
    print("Broken images:", broken or "none")
    page.screenshot(path=OUT / "readme_preview.png", full_page=True)
    browser.close()
print(f"Preview is in {OUT}")
