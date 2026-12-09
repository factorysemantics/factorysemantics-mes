"""A repair closed from the machine page's Maintenance tab records the part
it used, as one closed on the Maintenance page or the station screen does.

Structure report 2026-12-09, F1: "one door got 'part used', one did not."
The machine page's Complete button asked for the findings in a browser
prompt and nothing else, so a repair closed there booked no part to the
ERP. It now opens the same close form, built on `FS.partUsed` and
`FS.partPicker`.

Marked `browser` as well as `slow`: `pytest -m browser` is the tier CI runs
Chromium for.
"""

import json
import time

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.browser]

MACHINE = "MIX01"


@pytest.fixture(scope="module")
def plant(serve_plant):
    """The demo plant with one repair on MIX01, started and not finished."""

    def _seed(session):
        from fsmes.services import maintenance
        order = maintenance.raise_corrective(session, equipment_code=MACHINE,
                                             summary="Agitator seal weeping")
        maintenance.start(session, order.code)

    with serve_plant(_seed, name="machine-part") as served:
        yield served.base


@pytest.fixture(scope="module")
def page(plant):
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
            open_page = context.new_page()
            open_page.goto(f"{plant}/dashboard/machine/{MACHINE}", wait_until="load", timeout=30000)
            open_page.click("button.tab[data-tab=maintenance]")
            yield open_page
            open_page.close()
            chromium.close()
    except PlaywrightError as err:          # no browser binary on this machine
        pytest.skip(f"chromium is not installed for playwright: {err}")


def _orders(page, plant) -> list[dict]:
    return page.request.get(f"{plant}/maintenance/orders?equipment={MACHINE}").json()["items"]


def test_complete_opens_a_form_with_part_used_and_no_prompt(page):
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    page.get_by_role("button", name="Complete…").click()
    page.wait_for_selector("#maint-complete:not(.hidden)", timeout=15000)
    assert not dialogs, f"the machine page still asks in a browser prompt: {dialogs}"
    for label in ("What was found / done?", "Part used (code, if any)", "How many"):
        assert page.get_by_label(label, exact=True).count() == 1, label


def test_the_completed_repair_carries_the_part_and_the_findings(page, plant):
    page.get_by_label("What was found / done?", exact=True).fill("seal replaced")
    page.get_by_label("Part used (code, if any)", exact=True).fill("SP-SEAL-40")
    page.get_by_label("How many", exact=True).fill("2")
    page.click("#maint-confirm")
    page.wait_for_selector("#maint-complete.hidden", state="attached", timeout=15000)

    done = None
    for _ in range(50):
        done = next((o for o in _orders(page, plant) if o["status"] == "done"), None)
        if done:
            break
        time.sleep(0.2)
    assert done, "the repair was not completed"
    assert (done["part_code"], done["part_qty"], done["findings"]) == ("SP-SEAL-40", 2, "seal replaced")
