"""One lost write in a gauge-study load costs that case, not the run, and a rerun mends it.

The lab, 2026-12-04 05:05 (the steward, on the manager's yes in Scott's
name): `fsmes sim-gage-study labs/cutlery/gage_studies.json all` ran the
second a fresh plant first answered. The audit trail shows gauge.registered
DEP-03 and then nothing: the calibration that follows never landed, and the
whole command ended with no study made for any of the three cases. On the
rerun the loader found DEP-03 on the register, skipped its calibration (it
calibrated only a gauge it had just registered), and the product rightly
refused to judge a study on a never-calibrated gauge.

Now a case whose write fails is reported for that case and the others still
load, and a case gauge that is on the register but was never calibrated is
calibrated on the rerun. A gauge with calibration history is not touched.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from fsmes.sim import gage_study

CASES = gage_study.load(Path(__file__).resolve().parents[1] / "labs" / "cutlery" / "gage_studies.json")
NAMES = sorted(CASES)


@pytest.fixture()
def engineer(admin):
    """The demo plant with the cutlery pack's materials and the two
    specifications the first two cases borrow, as in the simulator's own test."""
    for code in ("UT-FORK", "UT-SPOON", "UT-KNIFE"):
        r = admin.post("/masterdata/materials", json={"code": code, "name": code, "type": "finished"})
        assert r.status_code in (200, 201), r.text
    for material, characteristic, low, high in (
        ("UT-FORK", "thickness_mm", 1.9, 2.3),
        ("UT-SPOON", "bowl_depth_mm", 8.5, 9.5),
    ):
        r = admin.post(
            "/quality/specs",
            json={
                "material": material,
                "characteristic": characteristic,
                "unit": "mm",
                "min_value": low,
                "max_value": high,
            },
        )
        assert r.status_code in (200, 201), r.text
    return admin


class LosesOneWrite:
    """The signed-in client, except that the first POST to `path` times out
    before the plant sees it - the client giving up while the plant is busy."""

    def __init__(self, client, path: str):
        self.client, self.path, self.lost = client, path, False

    def get(self, *a, **kw):
        return self.client.get(*a, **kw)

    def post(self, url, *a, **kw):
        if url == self.path and not self.lost:
            self.lost = True
            raise httpx.ReadTimeout("timed out", request=httpx.Request("POST", "http://plant" + url))
        return self.client.post(url, *a, **kw)


def _gauge(client, code: str) -> dict:
    rows = client.get(f"/quality/gauges?q={code}").json()["gauges"]
    return next(g for g in rows if g["code"] == code)


def test_a_lost_calibration_is_reported_for_its_case_and_the_other_cases_still_load(engineer):
    victim = NAMES[0]
    gauge = CASES[victim].gauge
    flaky = LosesOneWrite(engineer, f"/quality/gauges/{gauge}/calibrate")
    said: list[str] = []

    failed = gage_study.run_all(flaky, CASES, NAMES, say=said.append)

    assert flaky.lost and failed == 1, said
    lost = [line for line in said if line.startswith(f"{victim}:")]
    assert lost and "not made" in lost[0] and f"POST /quality/gauges/{gauge}/calibrate" in lost[0], said
    assert "ReadTimeout" in lost[0] and "again" in lost[0]
    for name in NAMES[1:]:
        assert any(line.startswith(f"{name}: {CASES[name].study} -") for line in said), said
    assert said.count("    matches its answer key") == len(NAMES) - 1, said
    assert _gauge(engineer, gauge)["never_calibrated"], "the half-made gauge is what the lab was left with"


def test_a_rerun_calibrates_the_gauge_left_uncalibrated_and_the_case_matches_its_key(engineer):
    victim = NAMES[0]
    gauge = CASES[victim].gauge
    gage_study.run_all(
        LosesOneWrite(engineer, f"/quality/gauges/{gauge}/calibrate"), CASES, [victim], say=lambda _: None
    )
    assert _gauge(engineer, gauge)["never_calibrated"]

    said: list[str] = []
    assert gage_study.run_all(engineer, CASES, [victim], say=said.append) == 0, said
    assert said[-1] == "    matches its answer key", said
    assert not _gauge(engineer, gauge)["never_calibrated"]


def test_a_refusal_in_one_case_does_not_stop_the_next(engineer):
    r = engineer.post(
        "/quality/specs",
        json={
            "material": "UT-KNIFE",
            "characteristic": "bolster_width_mm",
            "unit": "mm",
            "min_value": 11.0,
            "max_value": 13.0,
        },
    )
    assert r.status_code in (200, 201), r.text
    said: list[str] = []
    failed = gage_study.run_all(engineer, CASES, NAMES, say=said.append)
    assert failed == 1, said
    assert any(line.startswith("wandering-process: refused -") for line in said), said
    assert said.count("    matches its answer key") == len(NAMES) - 1, said


def test_a_gauge_with_calibration_history_is_not_calibrated_again(engineer):
    case = CASES[NAMES[0]]
    r = engineer.post(
        "/quality/gauges",
        json={
            "code": case.gauge,
            "name": case.gauge_name,
            "kind": case.gauge_kind,
            "interval_days": 365,
            "resolution": case.resolution,
        },
    )
    assert r.status_code in (200, 201), r.text
    r = engineer.post(
        f"/quality/gauges/{case.gauge}/calibrate",
        json={"result": "pass", "performed_by": "the plant's own lab", "performed_on": "2026-11-01"},
    )
    assert r.status_code in (200, 201), r.text
    before = _gauge(engineer, case.gauge)["last_calibrated"]

    gage_study.run_all(engineer, CASES, [case.name], say=lambda _: None)

    assert _gauge(engineer, case.gauge)["last_calibrated"] == before
