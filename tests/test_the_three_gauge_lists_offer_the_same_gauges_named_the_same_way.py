"""The Floor's check, the station's check and the gauge-study plan offer the
same gauges, named the same way.

Structure report 2026-12-09, F2: the gauge list was built three times and
the three disagreed. The Floor and the station left out a lost gauge and
named an overdue one; the gauge-study plan offered every gauge, the lost one
too, and named none. Out of service was named nowhere. Now all three draw
from `FS.gaugeOptions` in `common.js`. This answers the gauges-and-gage-rr
complaint's "How can we track them?": a gauge that cannot be trusted says
so wherever somebody picks it.

Marked `browser` as well as `slow`: `pytest -m browser` is the tier CI runs
Chromium for.
"""

import json
from datetime import date, timedelta

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.browser]


@pytest.fixture(scope="module")
def plant(serve_plant):
    """Four gauges: one in calibration, one overdue, one that failed its
    calibration (out of service), and one lost."""

    def _seed(session):
        from fsmes.domain.gauges import GaugeStatus
        from fsmes.services import gauges

        long_ago = date.today() - timedelta(days=400)
        for code, name in (("G-OK", "Caliper ok"), ("G-LATE", "Caliper late"),
                           ("G-OFF", "Caliper off"), ("G-LOST", "Caliper lost")):
            gauges.register(session, code=code, name=name, interval_days=365, actor="test")
        gauges.calibrate(session, "G-OK", result="pass", performed_by="QA", actor="test")
        gauges.calibrate(session, "G-LATE", result="pass", performed_by="QA",
                         performed_on=long_ago, actor="test")
        gauges.calibrate(session, "G-OFF", result="fail_as_found", performed_by="QA", actor="test")
        gauges.calibrate(session, "G-LOST", result="pass", performed_by="QA", actor="test")
        gauges.get(session, "G-LOST").status = GaugeStatus.LOST
        session.flush()

    with serve_plant(_seed, name="gauge-lists") as served:
        yield served.base


@pytest.fixture(scope="module")
def browser(plant):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    from playwright.sync_api import Error as PlaywrightError

    try:
        with sync_playwright() as pw:
            chromium = pw.chromium.launch()
            context = chromium.new_context(viewport={"width": 1280, "height": 900})
            reply = context.request.post(
                f"{plant}/auth/login", data=json.dumps({"code": "ADMIN", "password": "admin"}),
                headers={"Content-Type": "application/json"})
            assert reply.ok, f"sign-in failed: {reply.status}"
            yield context
            chromium.close()
    except PlaywrightError as err:          # no browser binary on this machine
        pytest.skip(f"chromium is not installed for playwright: {err}")


def _options(browser, url: str, selector: str) -> dict[str, str]:
    page = browser.new_page()
    try:
        page.goto(url, wait_until="load", timeout=30000)
        found = f"[...document.querySelectorAll('{selector} option')]"
        page.wait_for_function(f"{found}.some(o => o.value === 'G-OK')", timeout=15000)
        return dict(page.evaluate(f"{found}.map(o => [o.value, o.label || o.textContent])"))
    finally:
        page.close()


EXPECTED = {
    "G-OK": "Caliper ok",
    "G-LATE": "Caliper late — calibration overdue",
    "G-OFF": "Caliper off — out of service",
}


def test_the_floors_check_offers_the_register_less_the_lost_gauge(browser, plant):
    assert _options(browser, f"{plant}/dashboard", "#gauge-options") == EXPECTED


def test_the_stations_check_offers_the_same_list(browser, plant):
    assert _options(browser, f"{plant}/dashboard/station?m=MIX01", "#q-gauge-options") == EXPECTED


def test_the_gauge_study_plan_offers_the_same_gauges_with_their_codes(browser, plant):
    got = _options(browser, f"{plant}/dashboard/gauges/studies", "#plan-gauge")
    assert got == {code: f"{code} — {label}" for code, label in EXPECTED.items()}
