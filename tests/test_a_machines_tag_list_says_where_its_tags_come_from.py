"""A machine's tag list says where its tags come from, in words.

Complaint set-up-tags-in-ui (Scott): "That same engineer would need to setup
tags through the UI as well." The walk on 2026-12-03 opened a machine page and
read its tag list "labelled 'from manifest', so I couldn't tell whether tags
come from the machine itself or from a file". Engineering > Tags now says where
tags are defined (#373); this is the same answer on the machine page: the count
says which of the three sources the list came from in words, and the panel says
tags are not added there and points at Engineering > Tags.
"""

import re
from pathlib import Path

from sqlalchemy import select

from fsmes.domain import Equipment
from fsmes.services import tags

WEB = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web"


def _words() -> dict[str, str]:
    """The TAG_SOURCE table in machine.js, key to words."""
    script = (WEB / "machine.js").read_text(encoding="utf-8")
    table = re.search(r"const TAG_SOURCE = \{(.*?)\n\};", script, re.S)
    assert table, "machine.js has no TAG_SOURCE table"
    return dict(re.findall(r'^\s*"?([a-z ]+?)"?:\s*"([^"]+)"', table.group(1), re.M))


def test_every_source_the_service_names_has_words_on_the_machine_page(session):
    unit = session.scalar(select(Equipment).limit(1))
    described = {"tags": ["State"], "meta": {"State": {"kind": "state"}}}
    seen = {
        tags.snapshot(session, unit, cat={unit.code: described})["source"],
        tags.snapshot(session, unit, cat={unit.code: {"tags": ["State"]}})["source"],
        tags.snapshot(session, unit, cat={})["source"],
    }
    assert seen == {"manifest", "tag map", "history"}
    words = _words()
    assert set(words) == seen
    assert "tag manifest" in words["manifest"]
    assert "tag map" in words["tag map"]
    assert "no tag map" in words["history"]


def test_the_count_reads_the_words_not_the_bare_source():
    script = (WEB / "machine.js").read_text(encoding="utf-8")
    assert "(from ${snap.source})" not in script
    assert "TAG_SOURCE[snap.source]" in script


def test_the_tags_panel_says_tags_are_not_added_here_and_where_to_look():
    page = (WEB / "machine.html").read_text(encoding="utf-8")
    panel = page[page.index('id="tag-count"') : page.index('id="tags-table"')]
    assert "Tags are not added here" in panel
    assert "tag map" in panel
    assert '<a href="/dashboard/tags" data-assist="machine-tags-where-defined">Engineering \u203a Tags</a>' in panel
