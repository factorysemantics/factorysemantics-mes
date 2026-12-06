"""The routing list's filter and the routing form name their material boxes apart.

The night walks of 2026-12-05 and 2026-12-06 (card routing-to-cost-centers)
both filled in "Define a routing" and both tripped on the same thing: "The
form's Material drop-down has the same label as the filter above the list,
so my first pick hit the wrong one." The filter over the list and the form's
box were both named "Material", so a reader of the page - a walker, a screen
reader - asking for the material box got two and took the first.

Now the filter says what it does, "Show routings for material", and the one
box on the page named "Material" is the form's. Asked here the way a
person's tools ask, by label, on the shared demo plant.
"""

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.browser]


def test_one_box_on_the_admin_page_is_named_material_and_it_is_the_forms(live_server):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context()
            live_server.sign_in(context)
            page = context.new_page()
            page.goto(f"{live_server.base}/dashboard/admin")
            page.locator("#r-material option").nth(1).wait_for(state="attached", timeout=10000)

            material = page.get_by_label("Material", exact=True)
            assert material.count() == 1
            assert material.get_attribute("id") == "routing-material"

            show = page.get_by_label("Show routings for material", exact=True)
            assert show.count() == 1
            assert show.get_attribute("id") == "r-material"

            # Picking a material by that name sets the new routing's, and
            # leaves the list's filter on "Any material".
            code = page.locator("#routing-material option").nth(1).get_attribute("value")
            material.select_option(code)
            assert page.locator("#routing-material").input_value() == code
            assert page.locator("#r-material").input_value() == ""
        finally:
            browser.close()
