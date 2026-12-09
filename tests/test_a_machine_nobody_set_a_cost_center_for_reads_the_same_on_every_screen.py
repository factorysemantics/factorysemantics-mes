"""A machine with no cost center anywhere up its tree reads the same on
Setup > Admin and on Maintenance: "cost center unknown".

Structure report 2026-12-09, F3b: "who pays" was said in three words for
the one case. Admin's routing picker said "cost center unknown", the
Maintenance rows and the 3D panel (both through `FS.paysText`) said "no cost
center set", and Setup's equipment table a dash. `FS.paysText` now says
Admin's words. Setup's table keeps its dash: in that table a dash is how
every column says nobody has said, and
`test_the_equipment_screen_says_which_cost_center_a_band_inherits_and_from_where.py`
holds it there.

Marked `browser` as well as `slow`: `pytest -m browser` is the tier CI runs
Chromium for.
"""

import json

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.browser]

MACHINE = "MIX01"
SUMMARY = "Agitator seal weeping"
WORDS = "cost center unknown"


@pytest.fixture(scope="module")
def plant(serve_plant):
    """The demo plant, which sets no cost center on the mixer or above it,
    with one repair raised on the mixer."""

    def _seed(session):
        from fsmes.services import maintenance
        maintenance.raise_corrective(session, equipment_code=MACHINE, summary=SUMMARY)

    with serve_plant(_seed, name="cc-words") as served:
        yield served.base


@pytest.fixture(scope="module")
def context(plant):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    from playwright.sync_api import Error as PlaywrightError

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1400, "height": 900})
            reply = ctx.request.post(f"{plant}/auth/login", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"code": "ADMIN", "password": "admin"}))
            assert reply.ok, f"sign-in failed: {reply.status}"
            yield ctx
            browser.close()
    except PlaywrightError as err:          # no browser binary on this machine
        pytest.skip(f"chromium is not installed for playwright: {err}")


def test_the_plant_really_sets_none_above_the_mixer(context, plant):
    [order] = [o for o in context.request.get(f"{plant}/maintenance/orders?equipment={MACHINE}").json()["items"]
               if o["summary"] == SUMMARY]
    assert order["pays"] == {"cost_center": None, "cost_center_from": None}


def test_admins_routing_picker_says_cost_center_unknown(context, plant):
    page = context.new_page()
    try:
        page.goto(f"{plant}/dashboard/admin", wait_until="load", timeout=30000)
        page.wait_for_function(
            """(m) => [...document.querySelectorAll('select[name="op-equipment"] option')]
                 .some((o) => o.value === m && o.textContent.includes('cost center'))""",
            arg=MACHINE, timeout=15000)
        text = page.evaluate(
            """(m) => [...document.querySelectorAll('select[name="op-equipment"] option')]
                 .find((o) => o.value === m).textContent""", MACHINE)
        assert text.endswith(WORDS), text
    finally:
        page.close()


def test_maintenances_work_row_says_the_same_words(context, plant):
    page = context.new_page()
    try:
        page.goto(f"{plant}/dashboard/maintenance#work", wait_until="load", timeout=30000)
        page.wait_for_function(
            """(s) => [...document.querySelectorAll('#work-list li')].some(li =>
                 li.textContent.includes(s) && li.querySelector('.pays'))""",
            arg=SUMMARY, timeout=15000)
        pays = page.evaluate(
            """(s) => [...document.querySelectorAll('#work-list li')]
                 .find(li => li.textContent.includes(s)).querySelector('.pays').textContent""", SUMMARY)
        assert pays == f"Pays {WORDS}", pays
    finally:
        page.close()
