"""Isolated Chromium profile. Only loopback requests allowed."""

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page(viewport={"width": 375, "height": 780})
    page.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith("http://127.0.0.1:8000/")
            else route.abort()
        ),
    )
    page.set_default_timeout(12000)
    page.goto("http://127.0.0.1:8000/")
    assert page.request.post("http://127.0.0.1:8000/jobs", data={}).status == 403
    streams = []
    page.on(
        "response",
        lambda response: (
            streams.append(response.status) if "/events/" in response.url else None
        ),
    )
    page.check("#fail")
    page.focus("#topic")
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_contain_text("Retry scheduled")
    expect(page.locator("#content")).to_contain_text("[S01]", timeout=12000)
    expect(page.locator("#status")).to_contain_text("Attempt 2")
    assert 200 in streams, streams
    page.click("#subscribe")
    page.click("#due")
    expect(page.locator("#mail")).to_contain_text(
        "reader@example.invalid", timeout=12000
    )
    expect(page.locator("#mail")).to_contain_text("Captured locally")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path="docs/demo-mobile.png", full_page=True)
    page.set_viewport_size({"width": 1280, "height": 900})
    page.screenshot(path="docs/demo-desktop.png", full_page=True)
    page.evaluate("window.EventSource = null")
    page.fill("#topic", "<script>alert(1)</script>")
    page.uncheck("#fail")
    page.click("#generate")
    expect(page.locator("#content")).to_contain_text("No supporting sources")
    expect(page.locator("#title")).to_have_text("<script>alert(1)</script>")
    browser.close()
    print(
        "PASS browser: retry, digest, subscription, scheduled mailbox, 375px, abstention"
    )
