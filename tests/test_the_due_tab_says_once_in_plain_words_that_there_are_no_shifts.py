"""The Due tab says once, in plain words, that the plant has no shift patterns.

On Maintenance > Due a plant with no shift patterns was told twice - at the
top and again under who is on - in a programmer's sentence: "define them in
master data (a plant pack's shifts.json, or `fsmes` master data)" (the
manager's word in Scott's name, 2026-11-28). The service's sentence is plain
now and says where shifts are added (the Schedule page,
under Orders); the roster no longer repeats it.
"""

from __future__ import annotations

import pytest

from fsmes.services import calendar


def test_the_no_patterns_sentence_is_plain_and_says_where_to_add_them(session):
    said = calendar.nothing_to_window(session, None)
    assert said.startswith("this plant has no shift patterns yet")
    assert "the Schedule page, under Orders" in said
    for programmer in ("shifts.json", "`", "windowed", "pack"):
        assert programmer not in said, programmer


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
def test_the_due_tab_says_it_once_and_starts_with_a_capital(browser, live_server):
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    try:
        live_server.sign_in(context)
        page = context.new_page()
        page.goto(f"{live_server.base}/dashboard/maintenance#due", wait_until="load", timeout=30000)
        page.wait_for_function(
            "() => document.querySelector('#shift-sentence').textContent.includes('shift patterns')"
            " && document.querySelector('#roster-count').textContent.includes('no shift')",
            timeout=20000)
        sentence = page.text_content("#shift-sentence")
        assert sentence.startswith("This plant has no shift patterns yet"), sentence
        assert sentence.endswith("."), sentence
        due = page.inner_text('section[data-panel="due"]')
        assert due.count("no shift patterns") == 1, due
        assert "shifts.json" not in due
    finally:
        context.close()
