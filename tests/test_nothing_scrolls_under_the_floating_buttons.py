"""Nothing a page says scrolls under the floating Design and Assistant buttons.

The two launchers float in the bottom-right corner of every screen. The page
already kept room at its end for them (test_nothing_on_a_page_hides_under_
the_floating_buttons.py), but mid-scroll they still sat on whatever passed
under the corner. The steward's walk of 2026-12-04 found them over a machine's
Tags note and its Age column, Quality's "Export non-conformances" button, and
Setup > Ops's Created column; the order (on the manager's yes) was to mend
every page at once.

So the launchers tuck into round chips, and a page that shows them keeps a
strip on its right for them. Asked here of every dashboard screen at a
laptop's 1280 x 720, scrolled top to bottom: under each chip there is only
the page's own background.
"""

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web"

SCREENS = [
    "/dashboard",
    "/dashboard/orders",
    "/dashboard/station",
    "/dashboard/machines",
    "/dashboard/machine/MIX01",
    "/dashboard/quality",
    "/dashboard/severities",
    "/dashboard/reasons",
    "/dashboard/analysis",
    "/dashboard/admin",
    "/dashboard/ops",
    "/dashboard/masterdata",
    "/dashboard/instructions",
    "/dashboard/maintenance",
    "/dashboard/schedule",
    "/dashboard/triggers",
    "/dashboard/adjustments",
    "/dashboard/trace",
    "/dashboard/gauges",
    "/dashboard/gauges/studies",
    "/dashboard/spc",
    "/dashboard/tags",
    "/dashboard/ai",
]

#: For each launcher on screen, what lies under it other than the page's background.
UNDER = """() => {
  const found = [];
  for (const chip of document.querySelectorAll("body > .assist-launch, body > .design-launch")) {
    const r = chip.getBoundingClientRect();
    if (!r.width) continue;
    for (const [x, y] of [[r.left + 1, r.top + 1], [r.right - 1, r.top + 1], [r.left + 1, r.bottom - 1],
                          [r.right - 1, r.bottom - 1], [r.left + r.width / 2, r.top + r.height / 2]]) {
      for (const el of document.elementsFromPoint(x, y)) {
        if (chip.contains(el) || el === document.body || el === document.documentElement) continue;
        const what = (el.id ? "#" + el.id : el.tagName.toLowerCase() + (el.className && typeof el.className === "string"
          ? "." + el.className.trim().split(/\\s+/)[0] : ""));
        found.push(`${chip.className} over ${what} "${(el.textContent || "").trim().slice(0, 30)}"`);
        break;
      }
    }
  }
  return [...new Set(found)];
}"""


def _rule(css: str, selector: str) -> str:
    blocks = re.findall(r"(?:^|\n)" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert blocks, f"no rule for {selector}"
    return " ".join(blocks)


def _px(block: str, prop: str) -> int:
    match = re.search(rf"(?<![-\w]){prop}:\s*(\d+)px", block)
    assert match, f"no {prop} in {block!r}"
    return int(match.group(1))


@pytest.mark.parametrize(("sheet", "launcher"), [("assist.css", "assist-launch"), ("design.css", "design-launch")])
def test_a_page_keeps_a_strip_on_its_right_wider_than_the_launcher_chip(sheet, launcher):
    """The strip is kept from the first paint, not when a launcher arrives:
    the launchers are added after the page is drawn, and a strip that came
    with them moved the page under the reader (the Quality search box)."""
    strip = re.search(r"@media screen\s*\{\s*body\s*\{([^}]*)\}", (WEB / "assist.css").read_text(encoding="utf-8"))
    assert strip, "assist.css keeps no strip from the first paint"
    chip = _rule((WEB / sheet).read_text(encoding="utf-8"), f"body > .{launcher}")
    assert "font-size: 0" in chip, "the launcher is not tucked into a chip"
    assert _px(strip.group(1), "padding-right") >= _px(chip, "right") + _px(chip, "min-width") + 8


def test_every_page_with_the_design_button_has_the_strip_too():
    pages = [p.name for p in WEB.glob("*.html") if "/static/design.css" in p.read_text(encoding="utf-8")]
    assert pages
    assert [p for p in pages if "/static/assist.css" not in (WEB / p).read_text(encoding="utf-8")] == []


@pytest.mark.slow
@pytest.mark.browser
def test_nothing_on_any_screen_scrolls_under_the_launchers(serve_plant, tmp_path_factory):
    sync_playwright = pytest.importorskip(
        "playwright.sync_api", reason="the [dev] extra is not installed"
    ).sync_playwright
    store = tmp_path_factory.mktemp("floating-strip") / "design.db"
    env = {"MES_DESIGN_CHAT": "1", "MES_DESIGN_CLAUDE": "0", "MES_DESIGN_STORE": str(store)}
    with serve_plant(name="floating-strip", env=env) as plant, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 720})
            plant.sign_in(context)
            page = context.new_page()
            covered, missing = [], []
            for screen in SCREENS:
                page.goto(f"{plant.base}{screen}")
                try:
                    page.locator("body > .assist-launch").wait_for(timeout=10000)
                    page.locator("body > .design-launch").wait_for(timeout=10000)
                except Exception:  # named below; the other screens are still asked
                    missing.append(screen)
                    continue
                page.wait_for_load_state("networkidle")
                height = page.evaluate("document.documentElement.scrollHeight")
                for top in range(0, height, 240):
                    page.evaluate(f"scrollTo(0, {top})")
                    covered += [f"{screen} at {top}: {line}" for line in page.evaluate(UNDER)]
            assert missing == [], "no launchers to ask about"
            assert covered == []
        finally:
            browser.close()
