"""A tab clicked before the page has finished loading still opens.

Every page with tabs wired them only after its first answers came back
(`FS.tabs.init` at the end of each page's boot). On a slow machine that is
a second or more after the tab buttons are on the screen, and a click in
that second landed on a button nothing listened to: Maintenance stayed on
Due with the Work list empty. Found 2026-11-29 when #342's Part used test
went red on CI (3 of 8 on one busy core here); that test was mended to open
`#work` directly, and the manager's yes the same day (comms 825) asked for
the fault fixed in the pages with a test that clicks early on a slowed
machine.

The slow machine here is made certain rather than hoped for: the page's
first API call is held until after the click, so the click always comes
before the tabs would have been wired.
"""

from __future__ import annotations

from urllib.parse import urlparse

import pytest


@pytest.fixture(scope="module")
def browser():
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    from playwright.sync_api import Error as PlaywrightError

    try:
        with sync_playwright() as pw:
            chromium = pw.chromium.launch()
            yield chromium
            chromium.close()
    except PlaywrightError as err:
        pytest.skip(f"chromium is not installed for playwright: {err}")


@pytest.mark.slow
@pytest.mark.browser
def test_maintenance_opens_work_when_its_tab_is_clicked_while_the_page_still_loads(browser, live_server):
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    held = []
    try:
        live_server.sign_in(context)
        context.route(lambda url: urlparse(url).path == "/equipment/states",
                      lambda route: held.append(route))
        page = context.new_page()
        page.goto(f"{live_server.base}/dashboard/maintenance",
                  wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => document.querySelector('.tab[data-tab=\"work\"]')", timeout=10000)
        assert page.evaluate("() => location.hash") == ""
        page.click('.tab[data-tab="work"]', timeout=10000)
        # The page is still waiting for its machines: its tabs are not wired.
        assert len(held) == 1
        for route in held:
            route.continue_()
        page.wait_for_function(
            "() => document.querySelector('.tab[data-tab=\"work\"]')"
            ".getAttribute('aria-selected') === 'true'", timeout=20000)
        assert page.locator('.tab-panel[data-panel="work"]').is_visible()
        assert not page.locator('.tab-panel[data-panel="due"]').is_visible()
    finally:
        context.close()
