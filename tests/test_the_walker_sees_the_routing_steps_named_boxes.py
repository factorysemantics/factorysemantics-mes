"""The pretend user's screen reading names the routing step boxes.

Scott, 2026-11-10 (complaint routing-to-cost-centers): "had to setup a new
routing and assign it to cost centers in SAP. i wonder if we could do that
in fsmes?" The pretend engineer's card of 2026-12-03 says: "The machine
drop-downs have no label, so I had to pick them by position." They have a
label, "Step 10 machine" (#309), but the walker's screen reading lists only
the first 30 fields on a page. On Setup > Admin the role form's capability
boxes come first, one unnamed "checkbox" each, and they used up the list
before the routing form began.

So boxes to tick get their own short list, named by the label they sit in,
and the fields list keeps the boxes a person types into or picks from.
Asked on the shared demo plant; nothing is written.
"""

import pytest

from fsmes.sim.walk_browser import SCREEN_PROBE

pytestmark = [pytest.mark.slow, pytest.mark.browser]


def test_the_walker_sees_the_step_machine_box_by_its_name(live_server):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            live_server.sign_in(context)
            page = context.new_page()
            page.goto(f"{live_server.base}/dashboard/admin")
            page.locator("#ops select option").nth(1).wait_for(state="attached", timeout=10000)
            page.locator("#cap-checks input").first.wait_for(state="attached", timeout=10000)

            screen = page.evaluate(SCREEN_PROBE)
            fields = " | ".join(screen["fields"])
            assert "Step 10 machine [select" in fields, fields
            assert "Step 10 operation [input" in fields, fields
            # The capability boxes are still on the walker's screen, by name.
            first_cap = page.locator("#cap-checks input").first.get_attribute("value")
            assert any(first_cap in c for c in screen["choices"]), screen["choices"]
        finally:
            browser.close()
