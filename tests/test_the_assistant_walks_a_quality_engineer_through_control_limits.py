"""The assistant has a walk for control limits.

Scott, 2026-11-10 (complaint guide-adjust-control-limits): "quality had me
adjust the control limits for a measurement. it was a pain showing them.
could i setup an automated "guide" with the "assistant" to show a quality
engineer how to adjust control limits?" The pretend quality engineer's card
of 2026-12-03: "The assistant gave no path or screen name for the change."

Control limits here are worked out from the readings, not typed in, so the
walk says that on the SPC screen, shows where the chart explains its own
limits, and ends on the specifications, where the tolerance is kept. It is
offered to anybody who records checks, a quality inspector included.
"""

from __future__ import annotations

from fsmes.services import assistant
from fsmes.services import capabilities as caps


def _guide() -> dict:
    return next(g for g in assistant.GUIDES if g["id"] == "control-limits")


def test_a_quality_inspector_is_offered_the_control_limits_walk():
    inspector = set(caps.BUILTIN_ROLES["quality_inspector"]["capabilities"])
    assert "control-limits" in {g["id"] for g in assistant.visible_guides(inspector)}


def test_asking_how_to_change_control_limits_finds_it_without_a_model():
    for question in ("how do I change the control limits?",
                     "show me how to adjust control limits on a chart"):
        assert assistant.wants_showing(question), question
        found = assistant.lexical_match(question, assistant.GUIDES)
        assert found and found["id"] == "control-limits", question


def test_the_walk_names_the_screens_and_says_the_limits_are_not_typed_in():
    guide = _guide()
    pages = [step["page"] for step in guide["steps"]]
    assert pages[0] == "/dashboard/spc"
    assert pages[-1] == "/dashboard/masterdata"
    assert guide["steps"][-1]["tab"] == "specs"
    words = " ".join(step["body"] for step in guide["steps"])
    assert "not typed in" in words
    assert "Quality \u203a Configuration" in words
