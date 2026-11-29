"""The non-conformances' Status filter says how many records each choice holds.

A walk card, 2026-11-29 (close-nonconformance): a supervisor asked to close
one that had been dealt with found that "Still open" and "Awaiting a
decision" both listed all eight, and called the wording confusing. Both were
right - "Still open" holds the two below it, and nothing had been decided -
but the screen did not say so. Each option now carries its count, so
"Decided, not closed · 0" says there is nothing to close before anyone looks.
The counts follow the other filters, as the list does, and arriving late
they move nothing: a "Show me" ring placed round the search box before
they came stayed where the box had been (#354's browser check, 2026-11-29).
"""

import time

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.browser]


@pytest.fixture(scope="module")
def plant(serve_plant):
    """Three waiting for a decision (one of them major), one decided, one closed."""
    from fsmes.services import auth, quality

    def seed(session):
        auth.create_user(session, code="ADMIN", name="Plant administrator",
                         password="admin", role="admin")
        for text in ("Flash on the tines.", "Short shot.", "Sink mark on the handle."):
            quality.open_nc(session, description=text)
        quality.open_nc(session, description="Warped handle.", severity="major")
        decided = quality.open_nc(session, description="Bent tines.")
        quality.disposition_nc(session, decided.code, disposition="scrap", reason="Bent past use.")
        session.flush()
        done = quality.open_nc(session, description="Wrong colour.")
        quality.disposition_nc(session, done.code, disposition="rework", reason="Repainted.")
        quality.close_nc(session, done.code)

    env = {"MES_PLANT_TIMEZONE": "UTC", "MES_MODULES": None, "MES_WORDS": None,
           "MES_PLANT_NAME": None, "MES_TAG_MAP_FILE": None}
    with serve_plant(seed, name="ncstatus", env=env, demo=False) as served:
        yield served


def _options(page):
    return page.evaluate("() => [...document.querySelectorAll('#n-status option')].map(o => o.textContent)")


def test_each_status_choice_says_how_many_and_follows_the_severity(plant):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context()
            plant.sign_in(context)
            page = context.new_page()
            page.goto(f"{plant.base}/dashboard/quality")
            page.wait_for_function(
                "() => /·/.test(document.querySelector('#n-status option')?.textContent || '')",
                timeout=20000)

            assert _options(page) == ["Still open · 5", "Awaiting a decision · 4",
                                      "Decided, not closed · 1", "Closed · 1", "Any status · 6"]

            page.select_option("#n-severity", "major")
            page.wait_for_function(
                "() => document.querySelector('#n-status option')?.textContent === 'Still open · 1'",
                timeout=20000)
            assert _options(page) == ["Still open · 1", "Awaiting a decision · 1",
                                      "Decided, not closed · 0", "Closed · 0", "Any status · 1"]
        finally:
            browser.close()


def test_the_counts_arriving_late_do_not_move_the_search_box(plant):
    """The counts are asked for with limit=1; held back here, so the page is
    drawn without them first, as on a slow runner."""
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            plant.sign_in(context)
            page = context.new_page()
            page.route("**/quality/nonconformances?limit=1&*",
                       lambda route: (time.sleep(1.5), route.continue_()))
            page.goto(f"{plant.base}/dashboard/quality")
            page.wait_for_selector('[data-assist="nc-search"]', state="visible", timeout=20000)
            box = ("() => { const r = document.querySelector('[data-assist=\"nc-search\"]')"
                   ".getBoundingClientRect(); return [r.left, r.width]; }")
            before = page.evaluate(box)
            page.wait_for_function(
                "() => /·/.test(document.querySelector('#n-status option')?.textContent || '')",
                timeout=20000)
            assert page.evaluate(box) == before
        finally:
            browser.close()
