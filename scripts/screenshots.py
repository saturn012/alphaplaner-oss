"""Screenshots of the demo plan in WebKit at 390 and 1440 px: python scripts/screenshots.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import expect, sync_playwright  # noqa: E402

from scripts.live_demo import OWNER_TOKEN, DemoServer  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / 'docs' / 'screenshots'


def shoot(page, name, width):
    page.screenshot(path=str(OUT / f'{name}-{width}.png'), full_page=False)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with DemoServer() as server, sync_playwright() as runner:
        browser = runner.webkit.launch()
        for width, height in ((1440, 900), (390, 844)):
            page = browser.new_page(viewport={'width': width, 'height': height})
            page.goto(server.url)
            page.fill('#token', OWNER_TOKEN)
            page.click('#login-form button[type=submit]')
            expect(page.locator('#me')).to_contain_text('owner')
            shoot(page, 'plan', width)
            page.click('[data-tab=inbox]')
            shoot(page, 'inbox', width)
            page.click('[data-tab=plan]')
            page.click("button[data-task='WEB-4'][data-action=open-task]")
            expect(page.locator('#panel-body')).to_contain_text('Evidence')
            shoot(page, 'review-task', width)
            page.click('[data-action=close-panel]')
            page.click('[data-tab=proposals]')
            page.click("button[data-proposal='P-2']")
            expect(page.locator('#panel-body')).to_contain_text('Weekly review')
            shoot(page, 'weekly-review', width)
            page.click('[data-action=close-panel]')
            page.close()
        browser.close()


if __name__ == '__main__':
    main()
