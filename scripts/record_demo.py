"""Record a short video of the real Streamlit UI running the synthetic demo.

Usage:
    streamlit run app/streamlit_app.py --server.port 8502 --server.headless true   # terminal 1
    python scripts/record_demo.py --out demo-recording                             # terminal 2

Writes one .webm file into --out (not committed: recordings are build output, not source).
Requires `playwright install chromium`. Uses only the synthetic demo dataset.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

TABS = ["Quality summary", "Issues", "Rule results", "Profile", "Before vs after", "History"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", default="http://localhost:8502")
    parser.add_argument("--out", default="demo-recording")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1280, "height": 800}, record_video_dir=str(out), record_video_size={"width": 1280, "height": 800}
        )
        page = context.new_page()
        page.goto(args.ui, wait_until="networkidle")
        page.wait_for_timeout(1500)
        page.get_by_role("button", name="Run validation").click()
        page.get_by_role("tab", name="Quality summary").wait_for(timeout=60_000)
        page.wait_for_timeout(3000)
        for label in TABS:
            page.get_by_role("tab", name=label).click()
            page.wait_for_timeout(3500)
        video = page.video
        context.close()  # the video is finalised when the context closes
        print("saved", video.path())
        browser.close()


if __name__ == "__main__":
    main()
