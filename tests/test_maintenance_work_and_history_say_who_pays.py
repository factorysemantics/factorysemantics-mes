"""In a browser: Maintenance > Work shows who pays on an open request on a
heater band, and History shows it on the same request once it is closed
(2026-11-29).

One plant built from the cutlery pack, whose FORK1 line bills to CC-MOULD01;
a repair order is open on FORK1's heater band 2, which inherits it. The 3D
panel says "Pays CC-MOULD01 · from Moulding line FORK1" for that band, and
these rows use the same words (`FS.paysText`).

Marked `browser` as well as `slow`: `pytest -m browser` is the tier CI runs
Chromium for.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.browser]

CUTLERY = Path(__file__).resolve().parents[1] / "labs" / "cutlery"
BAND2 = "FORK1_Mold_HeaterZone2"
PAYS = "CC-MOULD01 · from Moulding line FORK1"


@pytest.fixture(scope="module")
def plant(serve_plant):
    from fsmes.pack import masterdata as pack
    from fsmes.services import auth, maintenance

    def seed(session):
        auth.create_user(session, code="ENG", name="Engineer", password="engineer", role="admin")
        pack.seed(session, CUTLERY / "masterdata")
        session.flush()
        maintenance.raise_corrective(session, equipment_code=BAND2, summary="Heater band 2 open circuit")

    with serve_plant(seed, name="whopays", env={"MES_PLANT_TIMEZONE": "UTC"}, demo=False) as served:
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
                                     data=json.dumps({"code": "ENG", "password": "engineer"}))
            assert reply.ok, f"sign-in failed: {reply.status}"
            yield ctx
            browser.close()
    except PlaywrightError as err:          # no browser binary on this machine
        pytest.skip(f"chromium is not installed for playwright: {err}")


def test_an_open_request_on_a_heater_band_shows_who_pays_on_the_work_tab_then_in_history(plant, context):
    page = context.new_page()
    page.goto(f"{plant}/dashboard/maintenance#work", wait_until="load", timeout=30000)
    page.wait_for_function(
        """(pays) => [...document.querySelectorAll('#work-list li')].some(li =>
             li.textContent.includes('Heater band 2 open circuit')
             && li.querySelector('.pays')?.textContent === 'Pays ' + pays)""",
        arg=PAYS, timeout=15000)

    work = context.request.get(f"{plant}/maintenance/orders?status=due").json()
    [order] = [o["code"] for o in work["items"] if o["equipment"] == BAND2]
    assert context.request.post(f"{plant}/maintenance/orders/{order}/start", data="{}",
                                headers={"Content-Type": "application/json"}).ok
    assert context.request.post(f"{plant}/maintenance/orders/{order}/complete",
                                data=json.dumps({"findings": "band replaced"}),
                                headers={"Content-Type": "application/json"}).ok

    page.goto(f"{plant}/dashboard/maintenance#history", wait_until="load", timeout=30000)
    page.wait_for_function(
        """([code, pays]) => [...document.querySelectorAll('#history-table tbody tr')].some(tr =>
             tr.querySelector('td.code')?.textContent === code
             && tr.querySelector('td.pays')?.textContent === pays)""",
        arg=[order, PAYS], timeout=15000)
    page.close()
