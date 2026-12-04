"""A link in running text reads clearly on every theme, on every screen.

The steward's look on 2026-12-04, on the manager's yes in Scott's name: the
links inside the new notes (Quality > Inspection history, Engineering > Tags,
the machine page's Tags box, Setup > Admin) were "dark blue on the dark page
and barely readable", and so was the product name in the header. A plain
<a> kept the browser's own blue, about 2:1 on the dark grounds; only the
fleet console's own sheet coloured its links.

One rule in themes.css, the sheet every screen loads, colours them all with
the theme's accent. These check the rule is there, that every screen loads
that sheet, that the accent clears 4.5:1 (WCAG AA for body text) on each
theme's grounds, and, in a browser, that a plain link really draws in it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web"
THEMES = ["control-room", "daylight", "high-contrast", "night-shift"]
GROUNDS = ["--bg", "--panel", "--panel-2"]


def _themes_css() -> str:
    return (WEB / "themes.css").read_text(encoding="utf-8")


def _block(theme: str) -> str:
    css = _themes_css()
    selector = ':root,\n:root[data-theme="control-room"]' if theme == "control-room" else f':root[data-theme="{theme}"]'
    return css.split(selector, 1)[1].split("}", 1)[0]


def _token(theme: str, name: str) -> str:
    found = re.search(rf"{re.escape(name)}:\s*(#[0-9a-fA-F]{{6}})\s*;", _block(theme))
    assert found, f"{theme} has no {name}"
    return found.group(1)


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_themes_css_colours_every_plain_link_with_the_accent():
    rules = re.findall(r"(?m)^a\s*\{([^}]*)\}", _themes_css())
    assert any(re.search(r"color:\s*var\(--accent\)", body) for body in rules), (
        "themes.css has no top-level rule colouring a plain <a> with the accent"
    )


@pytest.mark.parametrize("page", sorted(p.name for p in WEB.glob("*.html")))
def test_every_screen_loads_the_sheet_that_holds_the_link_rule(page):
    assert "/static/themes.css" in (WEB / page).read_text(encoding="utf-8")


@pytest.mark.parametrize("theme", THEMES)
def test_the_accent_reads_on_every_ground_of_every_theme(theme):
    accent = _token(theme, "--accent")
    for ground in GROUNDS:
        ratio = _contrast(accent, _token(theme, ground))
        assert ratio >= 4.5, f"{theme}: a link on {ground} is {ratio:.2f}:1"


def test_the_product_name_in_the_header_is_text_not_a_link_colour():
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    brand = re.search(r"(?m)^\.brand\s*\{([^}]*)\}", styles)
    assert brand and re.search(r"color:\s*var\(--text\)", brand.group(1))
    assert "text-decoration: none" in brand.group(1)


@pytest.mark.slow
@pytest.mark.browser
@pytest.mark.parametrize("theme", THEMES)
def test_a_plain_link_draws_in_the_accent_in_a_browser(theme):
    from playwright.sync_api import sync_playwright

    sheets = "".join(f"<style>{(WEB / s).read_text(encoding='utf-8')}</style>" for s in ("themes.css", "styles.css"))
    html = (
        f"<!doctype html><html data-theme='{theme}'><head>{sheets}</head><body>"
        "<header><a class='brand' href='/dashboard'>FactorySemantics<span> MES</span></a></header>"
        "<p class='muted small'>Readings are recorded on "
        "<a id='plain' href='/dashboard'>Floor &rsaquo; Quality check</a>.</p>"
        "</body></html>"
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_content(html)
        colour = page.evaluate(
            """() => {
                 const css = (el, p) => getComputedStyle(el).getPropertyValue(p).trim();
                 const probe = document.createElement('span');
                 document.body.append(probe);
                 const of = (v) => { probe.style.color = v; return getComputedStyle(probe).color; };
                 return {
                   link: css(document.querySelector('#plain'), 'color'),
                   brand: css(document.querySelector('.brand'), 'color'),
                   accent: of('var(--accent)'),
                   text: of('var(--text)'),
                 };
               }"""
        )
        browser.close()
    assert colour["link"] == colour["accent"], colour
    assert colour["brand"] == colour["text"], colour
