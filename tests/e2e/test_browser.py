"""Browser test in WebKit: login, XSS in task text, Plan with Grok (mock) line-by-line review.

Run with:  ALPHAPLANER_E2E=1 python -m pytest -q tests/e2e
"""
import json
import urllib.request

import pytest
from playwright.sync_api import expect, sync_playwright

from scripts.live_demo import OWNER_TOKEN, DemoServer

XSS = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=2</script>'


@pytest.fixture(scope='module')
def server():
    with DemoServer() as demo:
        yield demo


@pytest.fixture
def page(server):
    with sync_playwright() as runner:
        browser = runner.webkit.launch()
        page = browser.new_page(viewport={'width': 1440, 'height': 900})
        page.goto(server.url)
        page.fill('#token', OWNER_TOKEN)
        page.click('#login-form button[type=submit]')
        expect(page.locator('#me')).to_contain_text('owner')
        yield page
        browser.close()


def api(server, method, path, body):
    request = urllib.request.Request(server.url + path, method=method, data=json.dumps(body).encode(),
                                     headers={'Authorization': f'Bearer {OWNER_TOKEN}', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())


def test_wrong_token_shows_login(server):
    with sync_playwright() as runner:
        browser = runner.webkit.launch()
        page = browser.new_page()
        page.goto(server.url)
        page.fill('#token', 'wrong')
        page.click('#login-form button[type=submit]')
        expect(page.locator('#login-error')).to_contain_text('not accepted')
        browser.close()


def test_task_text_is_not_executed(server, page):
    task = api(server, 'POST', '/api/tasks', {'project': 'ops', 'title': XSS, 'description': XSS})['result']
    api(server, 'POST', f"/api/tasks/{task['id']}/comment", {'text': XSS})
    page.reload()
    row = page.locator(f".task[data-task='{task['id']}']")
    expect(row).to_contain_text('<img src=x')
    page.click(f"button[data-task='{task['id']}'][data-action=open-task]")
    expect(page.locator('#panel-body .detail-title')).to_have_text(XSS)
    assert page.locator('#view img, #panel-body img').count() == 0
    assert page.evaluate('window.__pwned') is None


def test_plan_with_grok_review_line_by_line(server, page):
    page.click('#grok-plan')
    page.fill('#ask-fields textarea[name=goal]', 'Open a tea pop-up shop')
    page.click('#ask-ok')
    panel = page.locator('#panel-body')
    expect(panel).to_contain_text('mock, not a live model')
    expect(panel.locator('[data-item]')).to_have_count(2)
    panel.locator('[data-item=i1] input[name=title]').fill('Agree on pop-up goals')
    panel.locator('[data-item=i2] input[name=accept]').uncheck()
    panel.locator('button[type=submit]').click()
    expect(panel).to_contain_text('partial')
    expect(panel.locator('[data-item=i1]')).to_contain_text('accepted')
    page.click('[data-action=close-panel]')
    page.click('[data-tab=plan]')
    row = page.locator('.task', has_text='Agree on pop-up goals')
    expect(row).to_contain_text('by Grok')
    row.locator('[data-action=open-task]').click()
    expect(page.locator('#panel-body')).to_contain_text('proposed by Grok')
    expect(page.locator('#panel-body')).to_contain_text('accepted by Owner')
