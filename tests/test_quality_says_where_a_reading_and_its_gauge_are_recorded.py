"""Quality's inspection history says where a reading, and its gauge, go in.

Scott, 2026-11-22 (complaint gauges-and-gage-rr): "Quality inspections don't
include gauges! How can we track them?" The pretend quality engineer's card
of 2026-12-03: "The gauge field on the quality check is optional and only
appears on the Floor page, not on Quality."

The history has a Gauge column, but nothing on the Quality screen said where
a reading is recorded. It says so now, with a link to the Floor's Quality
check form.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web"
LINE = re.compile(r'<p[^>]*data-assist="history-where-recorded"[^>]*>([\s\S]*?)</p>')


def test_the_history_names_the_form_a_reading_and_its_gauge_are_recorded_on():
    quality = (WEB / "quality.html").read_text(encoding="utf-8")
    history_at = quality.index("Inspection history")
    found = LINE.search(quality, history_at)
    assert found, "Inspection history does not say where readings are recorded"
    assert found.start() < quality.index('<table id="checks"'), "the line sits above the history table"
    words = re.sub(r"\s+", " ", found.group(1))
    assert "gauge" in words
    assert '<a href="/dashboard#form-quality">Floor \u203a Quality check</a>' in words
    floor = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="form-quality"' in floor and 'name="gauge"' in floor


@pytest.mark.slow
@pytest.mark.browser
def test_the_link_lands_on_the_quality_check_with_its_gauge_box(live_server):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context()
            live_server.sign_in(context)
            page = context.new_page()
            page.goto(f"{live_server.base}/dashboard/quality")
            page.get_by_role("link", name="Floor \u203a Quality check").click()
            page.wait_for_url("**/dashboard#form-quality")
            gauge = page.get_by_label("Gauge that took the reading")
            gauge.wait_for(state="visible")
            assert gauge.is_visible()
        finally:
            browser.close()
