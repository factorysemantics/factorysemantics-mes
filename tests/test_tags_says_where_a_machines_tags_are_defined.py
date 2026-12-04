"""Engineering > Tags says where a machine's tags are defined.

Scott, 2026-11-10 (complaint set-up-tags-in-ui): "That same engineer would
need to setup tags through the UI as well on a different walk." The pretend
engineer's card of 2026-12-03 found the Tags screens read-only and asked for
"a tag screen ... Or a note saying where tags get defined."

Tags here come from the plant's tag map, drafted from Engineering's
worksheet with `fsmes make-tag-map`; its path is on Setup > Ops. The screen
says so instead of leaving an engineer to hunt for an add button.
"""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web"
LINE = re.compile(r'<p[^>]*data-assist="tags-where-defined"[^>]*>([\s\S]*?)</p>')


def test_the_tags_screen_says_tags_come_from_the_tag_map_and_where_it_is():
    page = (WEB / "tags.html").read_text(encoding="utf-8")
    found = LINE.search(page)
    assert found, "Engineering > Tags does not say where tags are defined"
    assert found.start() < page.index('id="tags-table"'), "the line sits above the table"
    words = re.sub(r"\s+", " ", found.group(1))
    assert "not added on this screen" in words
    assert "tag map" in words
    assert "<code>fsmes make-tag-map</code>" in words
    assert '<a href="/dashboard/ops">Setup \u203a Ops</a>' in words


def test_the_command_it_names_is_a_real_command():
    from typer.testing import CliRunner

    from fsmes.cli import app

    result = CliRunner().invoke(app, ["make-tag-map", "--help"])
    assert result.exit_code == 0, result.output
    assert "worksheet" in result.output.lower()
