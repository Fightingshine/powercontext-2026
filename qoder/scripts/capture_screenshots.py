"""Capture UI screenshots for the project website and submission materials."""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs/screenshots"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:18881")
    parser.add_argument("--learner", default="陈同学")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(
            viewport={"width": 1440, "height": 1000}, device_scale_factor=1.5
        )
        page.goto(args.base, wait_until="networkidle")
        page.wait_for_selector(".hero")
        page.fill("#learner", args.learner)
        page.dispatch_event("#learner", "change")
        page.wait_for_timeout(900)
        page.screenshot(path=str(OUT / "01-library.png"))

        page.click('[data-tab="ask"]')
        page.fill("#question", "为什么 TCP 需要三次握手，两次不够吗？")
        page.click("#askBtn")
        page.wait_for_selector(".answer-card", timeout=90_000)
        page.wait_for_timeout(900)
        page.screenshot(path=str(OUT / "02-ask.png"))

        page.click('[data-tab="quiz"]')
        page.select_option("#quizCount", "5")
        page.click("#quizBtn")
        page.wait_for_selector(".quiz-card", timeout=90_000)
        first = page.locator(".quiz-card").first
        first.locator(".reveal").click()
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / "03-quiz.png"))
        ratings = ["mastered", "fuzzy", "forgot", "mastered", "fuzzy"]
        for index, card in enumerate(page.locator(".quiz-card").all()):
            card.locator(f'[data-rate="{ratings[index % len(ratings)]}"]').click()
            page.wait_for_timeout(450)
        page.wait_for_selector("#quizSummary:not(.hidden)", timeout=60_000)
        page.wait_for_timeout(800)
        page.locator("#quizSummary").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        page.screenshot(path=str(OUT / "04-quiz-summary.png"))

        page.click('[data-tab="plan"]')
        page.fill("#planDays", "5")
        page.fill("#planMinutes", "45")
        page.click("#planBtn")
        page.wait_for_selector(".plan-day", timeout=90_000)
        page.wait_for_timeout(900)
        page.screenshot(path=str(OUT / "05-plan.png"))

        page.click('[data-tab="memory"]')
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / "06-memory.png"))

        page.click("#evidenceBtn")
        page.wait_for_timeout(900)
        page.screenshot(path=str(OUT / "07-evidence.png"))
        browser.close()

    print(f"截图已保存到 {OUT}")
    for path in sorted(OUT.glob("*.png")):
        print(f"  {path.name} {path.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
