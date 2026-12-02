"""A new routing step starts on no machine, and is not saved without one.

Scott, 2026-11-10 (complaint routing-to-cost-centers): "had to setup a new
routing and assign it to cost centers in SAP. i wonder if we could do that
in fsmes?" On Setup > Admin > Routings each step's cost center comes from
the machine picked for it. The pretend engineer's card of 2026-12-02 found
every step's machine picker starting on the first node of the plant tree,
the enterprise, which reads "cost center unknown". A step whose picker was
never touched was saved as run on the whole company, and the row looked as
if a machine had been chosen.

So each step starts on "Choose a machine — it sets the cost center…", and the form says which step
still needs one rather than saving it. Asked on the shared demo plant;
nothing is written.
"""

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.browser]


def test_a_step_starts_on_no_machine_and_is_not_saved_without_one(live_server):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context()
            live_server.sign_in(context)
            posted = []
            context.on("request", lambda r: posted.append(r.url)
                       if r.method == "POST" and r.url.endswith("/masterdata/routings") else None)
            page = context.new_page()
            page.goto(f"{live_server.base}/dashboard/admin")
            form = page.locator("#form-routing")
            form.locator("#ops select option").nth(1).wait_for(state="attached", timeout=10000)

            machine = form.get_by_label("Step 10 machine", exact=True)
            assert machine.input_value() == ""
            assert machine.locator("option:checked").inner_text() == "Choose a machine — it sets the cost center…"
            # The machines are all still there to pick.
            assert machine.locator("option").count() > 2

            form.get_by_label("Routing code", exact=True).fill("RT-UNPLACED")
            form.get_by_label("Routing name", exact=True).fill("Nowhere yet")
            form.get_by_label("Step 10 operation", exact=True).fill("Mould")
            form.get_by_role("button", name="Create routing").click()
            page.locator("#toast", has_text="Choose a machine for step 10").wait_for(timeout=10000)
            assert posted == []
        finally:
            browser.close()
