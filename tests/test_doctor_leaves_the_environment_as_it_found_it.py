"""`fsmes doctor` reads a home and leaves the process as it found it.

To read a home's fleet the way `fsmes demo <plant> status` does, the report
points FSMES_PLANT_REGISTRY at that home's fleet file. It never put the old
value back. Anything that ran after a report in the same process - the next
test, most visibly - was handed the doctor's fleet, and once that folder was
gone, a FileNotFoundError on a fleet.toml it had never asked for. On
2026-12-03 twelve unrelated tests went red that way when the crew's test
runs began deleting a passed test's folder (manager, comms 2026-12 line 79).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from fsmes import plant as plants
from fsmes import standalone
from fsmes.doctor import gather


def a_home_with_a_fleet(where: Path) -> Path:
    home = where / "fsmes-home"
    (home / "data").mkdir(parents=True, exist_ok=True)
    standalone.fleet_file(home).write_text("packs = []\n", encoding="utf-8")
    return home


@pytest.fixture(autouse=True)
def _a_clean_cache():
    plants.environment.cache_clear()
    yield
    plants.environment.cache_clear()


def test_a_report_leaves_no_fleet_variable_where_there_was_none(tmp_path, monkeypatch):
    home = a_home_with_a_fleet(tmp_path)
    monkeypatch.setenv(standalone.HOME_ENV, str(home))
    # Set, then taken away: so the test itself puts back whatever was there.
    monkeypatch.setenv(plants.REGISTRY_ENV, "")
    monkeypatch.delenv(plants.REGISTRY_ENV)

    gather.report(home=home)

    assert plants.REGISTRY_ENV not in os.environ
    assert plants.environment() == {}, "the cached table is the doctor's fleet still"


def test_a_report_puts_back_the_fleet_that_was_named_before_it(tmp_path, monkeypatch):
    theirs = a_home_with_a_fleet(tmp_path / "theirs")
    mine = standalone.fleet_file(theirs)
    home = a_home_with_a_fleet(tmp_path / "doctored")
    monkeypatch.setenv(standalone.HOME_ENV, str(home))
    monkeypatch.setenv(plants.REGISTRY_ENV, str(mine))
    assert plants.environment()["registry"] == mine

    gather.report(home=home)

    assert os.environ[plants.REGISTRY_ENV] == str(mine)
    assert plants.environment()["registry"] == mine
