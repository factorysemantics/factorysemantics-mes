"""Maintenance's close form is outlined as a form, not as an error.

The repair order's close form (#complete-box) wore the station's red
`.reason` outline, because maintenance.html loads station.css for its queue,
and it read as something gone wrong (the manager's word in Scott's name,
2026-11-28: "It is a form, not an error"). maintenance.css gives this page's
boxes the accent outline Quality's disposition form already has.
"""

from __future__ import annotations

from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web"


def test_maintenance_css_outlines_its_boxes_in_the_accent_and_loads_after_the_station():
    css = (WEB / "maintenance.css").read_text(encoding="utf-8")
    assert ".reason { border-color: var(--accent); }" in css
    page = (WEB / "maintenance.html").read_text(encoding="utf-8")
    assert page.index("/static/station.css") < page.index("/static/maintenance.css")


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
def test_the_close_form_s_outline_is_the_accent_not_the_down_red(browser, live_server):
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    try:
        live_server.sign_in(context)
        page = context.new_page()
        page.goto(f"{live_server.base}/dashboard/maintenance#work", wait_until="load", timeout=30000)
        page.wait_for_selector("#work-list", state="attached", timeout=20000)
        colours = page.evaluate(
            """() => {
              const box = document.querySelector('#complete-box');
              const probe = (name) => {
                const el = document.createElement('div');
                el.style.color = `var(${name})`;
                document.body.appendChild(el);
                const c = getComputedStyle(el).color;
                el.remove();
                return c;
              };
              return {border: getComputedStyle(box).borderTopColor,
                      accent: probe('--accent'), down: probe('--down')};
            }""")
        assert colours["accent"] != colours["down"]
        assert colours["border"] == colours["accent"], colours
    finally:
        context.close()
