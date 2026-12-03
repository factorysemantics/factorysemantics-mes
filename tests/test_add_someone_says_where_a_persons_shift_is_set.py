"""Setup > Admin's "Add someone" says where a person's shift comes from.

Scott, 2026-11-10 (complaint new-user-groups-shifts): "i also had to create a
new user for maintenance where i had to assign him to the right personnel
groups to apply their shift schedule. it was confusing." The pretend
engineer's card of 2026-12-03 stopped on Add someone: "I could not find where
shift groups are kept."

In this product an account and a person are one record, and what groups a
person's shift and questions is where they normally work, set on Engineering >
Master data > People. Add someone now says so, with a link that opens that
tab.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web"
LINE = re.compile(r'<p[^>]*data-assist="admin-people-link"[^>]*>([\s\S]*?)</p>')


def test_add_someone_names_the_screen_where_a_persons_place_and_shift_are_set():
    admin = (WEB / "admin.html").read_text(encoding="utf-8")
    form_at = admin.index('id="form-user"')
    found = LINE.search(admin, form_at)
    assert found, "Add someone does not say where a person's place is set"
    assert found.start() < admin.index('id="roles-panel"'), "the line belongs to Add someone"
    words = re.sub(r"\s+", " ", found.group(1))
    assert "shift" in words
    assert '<a href="/dashboard/masterdata#people">Engineering \u203a Master data \u203a People</a>' in words


@pytest.mark.slow
@pytest.mark.browser
def test_the_link_opens_the_people_tab_with_where_they_work(live_server):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context()
            live_server.sign_in(context)
            page = context.new_page()
            page.goto(f"{live_server.base}/dashboard/admin")
            page.get_by_role("link", name="Engineering \u203a Master data \u203a People").click()
            page.wait_for_url("**/dashboard/masterdata#people")
            assert page.get_by_role("tab", name="People").get_attribute("aria-selected") == "true"
            assert page.get_by_label("Where they normally work").is_visible()
        finally:
            browser.close()
