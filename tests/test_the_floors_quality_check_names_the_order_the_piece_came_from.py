"""The Floor's Quality check can say which order the piece came from.

The operator walk on 2026-12-08 recorded a fork's length on the Floor's
Quality check and found "no field for the line or order. It only has an
optional machine field." The form posted every check with `order: null`, so
the Order column of the inspection history stayed empty for every reading
taken there, though the API has always taken an order.

The form now has an Order list, filled the way Book output fills its own:
the open orders on the machine named, through the same function. It lists
only orders that make the characteristic's material, starts at "No order"
(the order stays optional), and what is chosen is stored on the check. The
dispatch answer is held back by a route intercept, so the test waits for
the drawn options and not the empty list before them (house rule 6).
"""

import json
import time

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.browser]


@pytest.fixture(scope="module")
def plant(serve_plant):
    """A demo plant with WO-QC (FG-COLA) running at MIX01, op 10, and a
    sugar specification no order on MIX01 makes."""

    def _seed(session):
        from fsmes.services import quality, workorders
        quality.create_spec(session, material_code="RAW-SUGAR", characteristic="moisture",
                            unit="%", min_value=0.0, max_value=0.1)
        workorders.create(session, code="WO-QC", material_code="FG-COLA", quantity=100)
        workorders.release(session, "WO-QC")
        workorders.start_operation(session, "WO-QC", 10)

    with serve_plant(_seed, name="quality-order") as served:
        yield served.base


@pytest.fixture(scope="module")
def page(plant):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    from playwright.sync_api import Error as PlaywrightError

    def slowly(route):
        time.sleep(0.4)
        route.continue_()

    try:
        with sync_playwright() as pw:
            chromium = pw.chromium.launch()
            context = chromium.new_context(viewport={"width": 1280, "height": 900})
            reply = context.request.post(
                f"{plant}/auth/login", data=json.dumps({"code": "ADMIN", "password": "admin"}),
                headers={"Content-Type": "application/json"})
            assert reply.ok, f"sign-in failed: {reply.status}"
            open_page = context.new_page()
            open_page.route("**/workorders/dispatch?**", slowly)
            open_page.goto(f"{plant}/dashboard", wait_until="load", timeout=30000)
            open_page.wait_for_function(
                "!document.querySelector('#app').classList.contains('hidden')", timeout=15000)
            yield open_page
            open_page.close()
            chromium.close()
    except PlaywrightError as err:          # no browser binary on this machine
        pytest.skip(f"chromium is not installed for playwright: {err}")


ORDERS = "[...document.querySelectorAll('#form-quality [name=order] option')]"


def _orders(page) -> list[str]:
    return page.evaluate(f"{ORDERS}.map(o => o.value)")


def test_the_order_list_starts_at_no_order(page):
    page.wait_for_function(f"{ORDERS}.length > 0", timeout=15000)
    assert _orders(page) == [""]
    assert page.get_by_label("Order the check was taken on", exact=True).count() == 1


def test_a_check_taken_on_a_machine_is_stored_against_the_order_chosen(page, plant):
    page.select_option("#form-quality [name=spec]", "FG-COLA::brix")
    page.get_by_label("Machine the check was taken on", exact=True).fill("MIX01")
    page.wait_for_function(f"{ORDERS}.some(o => o.value === 'WO-QC')", timeout=15000)
    assert _orders(page)[0] == "", "no order is no longer the first choice"
    page.select_option("#form-quality [name=order]", "WO-QC")
    page.fill("#form-quality [name=value]", "10.4")
    page.click("#form-quality button")

    found = None
    for _ in range(50):
        listed = page.request.get(f"{plant}/quality/checks?order=WO-QC").json()
        if listed.get("items"):
            found = listed["items"][0]
            break
        time.sleep(0.2)
    assert found, "the check was not stored against WO-QC"
    assert found["value"] == 10.4


def test_orders_that_make_another_material_are_not_offered(page):
    box = page.get_by_label("Machine the check was taken on", exact=True)
    box.fill("MIX01")
    page.select_option("#form-quality [name=spec]", "RAW-SUGAR::moisture")
    page.wait_for_function(
        f"{ORDERS}.length === 1 && {ORDERS}[0].textContent.includes('no open RAW-SUGAR order')",
        timeout=15000)
    assert _orders(page) == [""]
