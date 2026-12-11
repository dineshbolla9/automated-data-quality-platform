"""Capture screenshots of the running UI and API docs for the README.

Usage:
    streamlit run app/streamlit_app.py --server.port 8502   # terminal 1
    uvicorn dqp.api:app --port 8000                          # terminal 2
    playwright install chromium                              # once
    python scripts/capture_screenshots.py
"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"
TABS = [
    ("Quality summary", "01_quality_summary.png"),
    ("Issues", "02_issues.png"),
    ("Rule results", "03_rule_results.png"),
    ("Profile", "04_profile.png"),
    ("Before vs after", "05_before_after.png"),
    ("History", "06_history.png"),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", default="http://localhost:8502")
    parser.add_argument("--api", default="http://localhost:8000")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1.5)
        page.goto(args.ui, wait_until="networkidle")
        page.get_by_role("button", name="Run validation").click()
        page.get_by_role("tab", name="Quality summary").wait_for(timeout=60_000)
        page.wait_for_timeout(4000)
        for label, filename in TABS:
            page.get_by_role("tab", name=label).click()
            page.wait_for_timeout(2500)
            page.screenshot(path=str(OUT / filename))
            print("saved", OUT / filename)
        page.goto(f"{args.api}/docs", wait_until="networkidle")
        page.wait_for_timeout(2000)
        page.screenshot(path=str(OUT / "07_api_docs.png"))
        print("saved", OUT / "07_api_docs.png")
        browser.close()


if __name__ == "__main__":
    main()
