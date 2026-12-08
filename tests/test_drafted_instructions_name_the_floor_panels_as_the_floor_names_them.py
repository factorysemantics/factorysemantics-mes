"""A drafted instruction sends the operator to a panel the floor screen has.

The operator walk on 2026-12-08 read a drafted routing instruction whose last
two steps said to record scrap "in the Report production panel"; the floor
screen calls that panel "Book output". The drafter hands the local model the
panel's name as a fact, so the name it hands over has to be one the floor
screen shows as a heading.
"""

import re
from pathlib import Path

from fsmes.services import drafting

FLOOR = Path(drafting.__file__).resolve().parents[1] / "web" / "index.html"


def _floor_headings() -> set[str]:
    return set(re.findall(r"<h3>([^<]+)</h3>", FLOOR.read_text(encoding="utf-8")))


def test_every_panel_a_drafted_instruction_names_is_a_heading_on_the_floor(session):
    headings = _floor_headings()
    assert "Book output" in headings and "Quality check" in headings

    places = [
        p["facts"][key]
        for p in drafting.proposals(session)
        for key in ("where_booked", "where_recorded")
        if key in p["facts"]
    ]
    assert any("Book output" in place for place in places)
    for place in places:
        named = re.fullmatch(r"the (.+) panel on the floor screen", place)
        assert named, place
        assert named.group(1) in headings, place
