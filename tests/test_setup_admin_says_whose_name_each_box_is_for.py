"""Setup > Admin says, in each box, whose name it is for.

The page is long and holds three forms - Add someone, Define a role, Define a
routing - and the routing's name box said only "Name". A walk on 2026-11-28
(card 2026-11-28-routing-to-cost-centers) typed a routing's name into the
person form: "several fields share the same label ("Name"), so my typing hit
the wrong form". A box's placeholder is what a person reads, so on this page
no two say the same thing and none is a bare "Name".
"""

from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ADMIN = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web" / "admin.html"


class _Placeholders(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        held = dict(attrs)
        if tag in ("input", "textarea") and held.get("type") != "search" and held.get("placeholder"):
            self.found.append(held["placeholder"])


def _placeholders() -> list[str]:
    reader = _Placeholders()
    reader.feed(ADMIN.read_text(encoding="utf-8"))
    return reader.found


def test_the_routing_name_box_says_it_is_the_routing_s_name():
    assert "Routing name" in _placeholders()


def test_no_box_on_the_page_is_a_bare_name_or_says_what_another_says():
    said = _placeholders()
    assert "Name" not in said
    assert [p for p, n in Counter(said).items() if n > 1] == []
