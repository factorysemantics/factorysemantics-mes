"""The assistant panel has one button called Ask, and it sends.

The walker clicked "Ask" in the assistant panel on four nights (2026-11-28,
11-29, 12-04, 12-08) and opened the analyst instead: the header's switch read
"Ask the analyst", came first, and answered to "Ask" as well as the send
button did. The switch now reads "Switch to the analyst" and, the other way,
"Back to the assistant"; neither starts with the word the send button is.
"""

import re
from pathlib import Path

ASSIST = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "web" / "assist.js"


def _switch_labels(source: str) -> list[str]:
    created = re.search(r'const swap = el\("button", null, "([^"]+)"\)', source)
    toggled = re.search(r'b\.textContent = kind === FLOOR \? "([^"]+)" : "([^"]+)"', source)
    assert created and toggled, "the switch's labels moved; find them again"
    return [created.group(1), *toggled.groups()]


def test_the_send_button_is_called_ask():
    source = ASSIST.read_text(encoding="utf-8")
    assert 'const send = el("button", null, "Ask");' in source


def test_no_label_of_the_switch_starts_with_ask():
    source = ASSIST.read_text(encoding="utf-8")
    labels = _switch_labels(source)
    for label in labels:
        assert not label.lower().startswith("ask"), label
    assert labels[0] == labels[1], "the switch is drawn with one label and drawn again with another"
