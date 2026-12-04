"""Setup > Ops says where the plant's OPC UA server is set, and how to connect another.

Scott, 2026-11-21 (complaint connect-opc-ua-server): "Connect the plant to an
OPC UA server ... and bring one machine's signals in." The pretend engineer's
card of 2026-12-04 found the endpoint on Setup > Ops shown read-only and
stopped there: "The endpoint and tag map are file paths on the host, not
editable in the screens."

That is by design: the endpoint and the tag map are the plant's own settings
(`MES_OPC_ENDPOINT`, `MES_TAG_MAP_FILE`), and the read-only commissioning
steps are a how-to with two commands that prove the connection. The screen
says so instead of leaving an engineer to hunt for an "add server" button.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "fsmes" / "web"
LINE = re.compile(r'<p[^>]*data-assist="ops-where-opc-is-set"[^>]*>([\s\S]*?)</p>')


def _words() -> str:
    page = (WEB / "ops.html").read_text(encoding="utf-8")
    found = LINE.search(page)
    assert found, "Setup > Ops does not say where the OPC UA server is set"
    facts = page.index('id="plant-facts"')
    assert facts < found.start() < page.index("<h2>Components</h2>"), (
        "the line sits under the plant's facts, in the same panel"
    )
    return re.sub(r"\s+", " ", found.group(1))


def test_ops_says_the_endpoint_is_a_setting_and_names_it():
    words = _words()
    assert "not changed on a screen" in words
    assert "<code>MES_OPC_ENDPOINT</code>" in words
    assert "<code>MES_TAG_MAP_FILE</code>" in words


def test_ops_names_the_how_to_and_it_exists():
    words = _words()
    assert "<code>docs/operate/opc-readonly.md</code>" in words
    assert (ROOT / "docs" / "operate" / "opc-readonly.md").is_file()
    assert "Connecting read-only to an OPC UA server" in words
    heading = (ROOT / "docs" / "operate" / "opc-readonly.md").read_text(encoding="utf-8").splitlines()[0]
    assert "Connecting read-only to an OPC UA server" in heading


@pytest.mark.parametrize("command", ["opc-browse", "opc-verify"])
def test_the_commands_it_names_are_real_commands(command):
    from typer.testing import CliRunner

    from fsmes.cli import app

    assert f"<code>fsmes {command}</code>" in _words()
    result = CliRunner().invoke(app, [command, "--help"])
    assert result.exit_code == 0, result.output
