"""The Quality page reads its status counts and its fallback severities from
the server, not from arithmetic and words of its own.

Structure report 2026-12-09, F5: "the Quality page adds up numbers and knows
the severity words. The status filter's counts are three API totals added up
in the page (`web/quality.js:694`). With no plant list, the severity filter
falls back to "major, minor", typed into the page (`:585`)."

Now the non-conformance list answers `by_status` - every state counted under
the other filters - and `/quality/severities` answers `built_in`, the codes
the product writes itself (`services/severities.PRODUCT_WRITES`). The page
reads both.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fsmes.services import quality, severities

QUALITY_JS = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web" / "quality.js"


def _seed_five(session):
    """Three waiting (one major), one decided, one closed."""
    for text in ("Flash on the tines.", "Short shot.", "Sink mark on the handle."):
        quality.open_nc(session, description=text)
    quality.open_nc(session, description="Warped handle.", severity="major")
    decided = quality.open_nc(session, description="Bent tines.")
    quality.disposition_nc(session, decided.code, disposition="scrap", reason="Bent past use.")
    session.flush()
    done = quality.open_nc(session, description="Wrong colour.")
    quality.disposition_nc(session, done.code, disposition="rework", reason="Repainted.")
    quality.close_nc(session, done.code)


def test_the_list_counts_every_state_under_the_other_filters(session, admin):
    _seed_five(session)
    session.commit()

    every = admin.get("/quality/nonconformances?limit=1").json()["by_status"]
    assert set(every) == {"open", "under_review", "dispositioned", "closed"}
    assert every["open"] >= 4 and every["dispositioned"] >= 1 and every["closed"] >= 1
    assert sum(every.values()) == admin.get("/quality/nonconformances?limit=1").json()["total"]

    # The status filter narrows the page, not the counts.
    closed_only = admin.get("/quality/nonconformances?limit=1&status=closed").json()
    assert closed_only["by_status"] == every
    assert closed_only["total"] == every["closed"]

    # The other filters narrow both.
    major = admin.get("/quality/nonconformances?limit=1&severity=major").json()["by_status"]
    assert major["open"] >= 1 and major["dispositioned"] == 0 and major["closed"] == 0


def test_the_severities_say_which_codes_the_product_writes(admin):
    body = admin.get("/quality/severities").json()
    assert body["built_in"] == [code for code, _ in severities.PRODUCT_WRITES]
    assert set(body["built_in"]) == {"minor", "major"}


def test_the_page_neither_adds_up_totals_nor_types_the_severity_words():
    source = QUALITY_JS.read_text(encoding="utf-8")
    assert "by_status" in source and "built_in" in source
    assert "NC_STATE_GROUPS" not in source
    assert '{ major: "major", minor: "minor" }' not in source


@pytest.fixture(scope="module")
def plant(serve_plant):
    """No severity list of its own, so the filter falls back to the built-in codes."""
    from fsmes.services import auth

    def seed(session):
        auth.create_user(session, code="ADMIN", name="Plant administrator",
                         password="admin", role="admin")
        _seed_five(session)

    env = {"MES_PLANT_TIMEZONE": "UTC", "MES_MODULES": None, "MES_WORDS": None,
           "MES_PLANT_NAME": None, "MES_TAG_MAP_FILE": None}
    with serve_plant(seed, name="nccounts", env=env, demo=False) as served:
        yield served


@pytest.mark.slow
@pytest.mark.browser
def test_the_filters_show_the_servers_counts_and_built_in_severities(plant):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed").sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            plant.sign_in(context)
            page = context.new_page()
            asked = []
            page.on("request", lambda r: asked.append(r.url) if "/quality/nonconformances?limit=1&" in r.url else None)
            page.goto(f"{plant.base}/dashboard/quality")
            page.wait_for_function(
                "() => /·/.test(document.querySelector('#n-status option')?.textContent || '')",
                timeout=20000)
            status = page.evaluate("() => [...document.querySelectorAll('#n-status option')].map(o => o.textContent)")
            assert status == ["Still open · 5", "Awaiting a decision · 4", "Decided, not closed · 1",
                              "Closed · 1", "Any status · 6"]
            severity = page.evaluate("() => [...document.querySelectorAll('#n-severity option')].map(o => o.value)")
            assert severity == [""] + [code for code, _ in severities.PRODUCT_WRITES]
            assert len(asked) == 1, asked
        finally:
            browser.close()
