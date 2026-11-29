"""A heater band that fails on the night shift is caught at the palletizer.

The scene (`labs/cutlery/scenes/cold-band-to-pallet.json`, the design in the
crew's `reports/sim-designs/2026-11-29-one-fault-whole-line-film.md`) is
coil-out's breakdown with nobody watching the chart: zone 2 of FORK1's barrel
heater fails at line minute 30, the melt sags from 214 C to about 199 C, and
the mould runs on cold, its forks short and light, for about thirty line
minutes. The pallets built then carry a length Cpk under 1.0; one built before
the fault carries at least 1.33. The mould is stopped at minute 68, repaired
as in coil-out (42 minutes down), restarted at 110, and runs healthy for
thirty minutes more, so the trend and the chart are seen to recover.

Three layers, as in coil-out's test:

- the scene's generated hour, with no plant: the melt, the cold stretch, the
  recovery;
- the pallets: a certificate's span of fork length checks before, in and
  after the cold stretch, through the MES's own capability arithmetic, on
  three seeds, and the answer key saying the same;
- FORK1_Mold's 140-minute hour played into a real (in-process) plant while
  the floor watches it: one corrective order, closed with 42 minutes down.

And the everyday shift and the two scenes on main are pinned.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import statistics
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import fsmes.domain  # noqa: F401  (register all tables)
from fsmes.db import Base
from fsmes.domain import Equipment, MaintenanceOrder
from fsmes.integrations.opc.tag_map import load_tag_map
from fsmes.pack import masterdata as pack_masterdata
from fsmes.services import auth, spc
from fsmes.sim import breakdown, generate

ROOT = Path(__file__).resolve().parents[1]
CUTLERY = ROOT / "labs" / "cutlery"
SCENES = CUTLERY / "scenes"
SCENE = SCENES / "cold-band-to-pallet.json"
SUPERVISOR, SUPERVISOR_PASSWORD = "FLOOR-SUP", "supervisor"
MOULD = "FORK1_Mold"
#: A pallet's certificate reads the checks from its first piece to its close
#: (`coa.gather_pallet`): about 1,600 line seconds on this plant.
PALLET_S = 1600


def _by_path(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def builder():
    """`labs/cutlery/scene.py`, imported by path: a lab tool, not a package."""
    return _by_path("cutlery_scene", CUTLERY / "scene.py")


def coil_out_test():
    """coil-out's test module, for its replay of a mould's hour into a plant."""
    return _by_path("coil_out_test", Path(__file__).parent
                    / "test_a_heater_band_that_burns_out_runs_a_fork_mould_cold_and_its_repair_order_says_how_long.py")


def the_scene() -> dict:
    return builder().load_scene(SCENE)


def the_specs() -> list[dict]:
    return json.loads((CUTLERY / "masterdata" / "quality_specs.json").read_text(encoding="utf-8"))


def the_spec(characteristic: str) -> dict:
    return next(s for s in the_specs() if (s["material"], s["characteristic"])
                == ("UT-FORK", characteristic))


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    return builder().build(SCENE, tmp_path_factory.mktemp("cold") / "cold-band-to-pallet")


@pytest.fixture(scope="module")
def key(built) -> dict:
    return json.loads((built / "answer-key.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def hour(built) -> list[dict]:
    with (built / "out" / f"{MOULD}.csv").open(encoding="ascii", newline="") as f:
        return list(csv.DictReader(f))


def _mean_melt(hour: list[dict], start: int, end: int) -> float:
    return statistics.fmean(float(r["MeltTemp"]) for r in hour[start:end])


def _checks(built: Path, characteristic: str, seed: int = 7) -> list[tuple[int, str, float]]:
    return breakdown.check_stream(the_scene(), built / "out", f"UT-FORK {characteristic}", seed)


def _cpk(values: list[float], characteristic: str) -> dict:
    spec = the_spec(characteristic)
    return spc.capability(values, spec["min"], spec["max"], fewest=spc.MIN_POINTS)


# --------------------------------------------- the scene's hour, no plant


def test_the_scene_is_coil_outs_breakdown_with_its_own_hour_and_the_same_repair():
    scene, coil = the_scene(), json.loads((SCENES / "coil-out.json").read_text(encoding="utf-8"))
    assert scene["breakdowns"] == coil["breakdowns"]
    assert scene["pieces"] == coil["pieces"]
    assert scene["masterdata"] == coil["masterdata"]
    assert scene["lines"]["FORK1"]["duration_s"] == 8400
    # Only the melt moves; its setpoint is no event's.
    assert {e.get("analog") for e in scene["events"]["FORK1"] if "analog" in e} == {"MeltTemp"}


def test_the_melt_sags_to_about_199_and_stays_cold_about_thirty_minutes_before_the_stop(
        hour, key):
    what = key["what_happened"]
    stop_s = int(what["minute_stopped"] * 60)
    assert _mean_melt(hour, 0, 1800) == pytest.approx(214.0, abs=1.0)
    assert _mean_melt(hour, 2520, stop_s) == pytest.approx(199.0, abs=1.0)
    below = breakdown.breakdowns(the_scene())[0].below
    cold = [t for t in range(1800, stop_s) if float(hour[t]["MeltTemp"]) < below]
    # Running, unwatched, with the melt under the threshold the forks follow.
    assert all(int(hour[t]["State"]) == 1 for t in range(cold[0], stop_s)
               if not 600 <= t < 690)
    assert (stop_s - cold[0]) / 60 >= 28


def test_the_chart_fires_and_nobody_stops_the_mould_for_half_an_hour(key):
    what = key["what_happened"]
    assert (what["minute_failed"], what["minute_stopped"], what["minute_restarted"],
            what["minutes_down"]) == (30.0, 68.0, 110.0, 42.0)
    fired = what["minute_chart_fired"]
    assert fired is not None and 30.0 < fired < 44.0
    assert what["minute_stopped"] - fired >= 25


def test_the_forks_come_out_short_not_wide(built):
    cold_length = [v for t, m, v in _checks(built, "length_mm") if 2480 <= t < 4080 and m == MOULD]
    warm_length = [v for t, m, v in _checks(built, "length_mm") if 200 <= t < 1800 and m == MOULD]
    assert statistics.fmean(cold_length) < statistics.fmean(warm_length) - 0.6
    # The spread of one mould's forks does not move: a shift, not a spread.
    assert statistics.stdev(cold_length) == pytest.approx(statistics.stdev(warm_length), rel=0.35)
    # Width does not follow the melt at all.
    cold_width = [v for t, m, v in _checks(built, "width_mm") if 2480 <= t < 4080]
    assert _cpk(cold_width, "width_mm")["cpk"] >= 1.33


def test_after_the_restart_the_mould_runs_healthy_at_least_twenty_minutes(built, hour, key):
    what = key["what_happened"]
    restart_s = int(what["minute_restarted"] * 60)
    assert (len(hour) - restart_s) / 60 >= 20
    assert all(int(r["State"]) == 1 for r in hour[restart_s + 1:])
    assert _mean_melt(hour, restart_s, len(hour)) == pytest.approx(214.0, abs=1.0)
    lengths = [v for t, m, v in _checks(built, "length_mm") if t >= restart_s + 60 and m == MOULD]
    assert statistics.fmean(lengths) == pytest.approx(165.0, abs=0.1)
    assert what["minute_stopped"] < what["minute_melt_back_in_band"] <= what["minute_restarted"]


# ----------------------------------------------------------- the pallets


@pytest.mark.parametrize("seed", [7, 11, 2026])
def test_a_pallet_before_the_fault_is_capable_one_in_the_cold_stretch_is_not_and_one_after_is_again(
        built, seed):
    checks = _checks(built, "length_mm", seed)

    def pallet(end_s: int) -> dict:
        values = [v for t, _, v in checks if end_s - PALLET_S <= t < end_s]
        assert len(values) >= spc.MIN_POINTS
        return _cpk(values, "length_mm")

    before, cold, after = pallet(1800), pallet(4080), pallet(8400)
    assert before["cpk"] >= 1.33, before
    assert cold["cpk"] < 1.0, cold
    assert after["cpk"] >= 1.33, after
    # Short: the cold pallet's mean has moved down, still inside the limits.
    assert the_spec("length_mm")["min"] < cold["centre"] < before["centre"] - 0.2


def test_the_answer_key_says_each_pallet_with_its_minutes_and_its_cpk(key):
    pallets = {p["name"]: p for p in key["what_happened"]["pallets"]}
    assert set(pallets) == {"before", "cold", "recovered"}
    assert pallets["before"]["to_minute"] <= key["what_happened"]["minute_failed"]
    assert pallets["cold"]["to_minute"] == key["what_happened"]["minute_stopped"]
    assert pallets["recovered"]["from_minute"] > key["what_happened"]["minute_restarted"]
    assert pallets["before"]["cpk"] >= 1.33
    assert pallets["cold"]["cpk"] < 1.0
    assert pallets["recovered"]["cpk"] >= 1.33
    # Every pallet has forks of the failed mould on it, so its trace goes there.
    assert all(p["checks_off_the_machine"] > 0 for p in pallets.values())
    assert all(p["checks"] >= spc.MIN_POINTS for p in pallets.values())


# ------------------------------------------- the hour, played into a plant


@pytest.fixture()
def plant(tmp_path, monkeypatch, built):
    """One cutlery plant, seeded from the scene's copy of the pack."""
    from fsmes.config import get_settings as settings_cache
    from fsmes.db import get_engine, get_sessionmaker

    monkeypatch.setenv("MES_DATABASE_URL", f"sqlite:///{(tmp_path / 'plant.db').as_posix()}")
    monkeypatch.setenv("MES_PLANT_TIMEZONE", "UTC")
    monkeypatch.setenv("MES_TAG_RETENTION_DAYS", "0")
    monkeypatch.setenv("MES_TAG_MAP_FILE", str(built / "tag_map.json"))
    for leaked in ("MES_MODULES", "MES_WORDS", "MES_PLANT_NAME", "MES_PLANT_LABEL",
                   "MES_REPLAY_DIR", "MES_SIM_SPEED"):
        monkeypatch.delenv(leaked, raising=False)
    for cache in (settings_cache, get_engine, get_sessionmaker):
        cache.cache_clear()

    engine = get_engine()
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    cycles = {m.equipment: m.cycle_seconds for m in load_tag_map(built / "tag_map.json")}
    pack_masterdata.seed(session, built / "masterdata", cycles)
    auth.ensure_builtin_roles(session)
    auth.create_user(session, code=SUPERVISOR, name="Simulated shift supervisor",
                     password=SUPERVISOR_PASSWORD, role="supervisor")
    session.commit()

    yield session

    session.close()
    engine.dispose()
    for cache in (settings_cache, get_engine, get_sessionmaker):
        cache.cache_clear()


def test_the_floor_raises_one_corrective_order_at_the_late_stop_and_closes_it_with_42_minutes(
        plant, hour, key):
    floor = json.loads((CUTLERY / "floor.json").read_text(encoding="utf-8"))
    coil_out_test().the_floor_watches(plant, builder().scened_floor(floor, the_scene()), hour)

    orders = list(plant.scalars(select(MaintenanceOrder)))
    assert len(orders) == 1, [(o.code, o.summary) for o in orders]  # not the warm stop at 10
    order = orders[0]
    assert order.equipment.code == f"{MOULD}_HeaterZone2"
    assert order.kind.value == "corrective" and order.status.value == "done"
    assert order.findings == "Heater zone 2 open circuit, band replaced"
    assert order.downtime_minutes == key["what_happened"]["minutes_down"] == 42.0
    machine = plant.scalar(select(Equipment).where(Equipment.code == MOULD))
    assert order.equipment.parent_id == machine.id


# ----------------------- the everyday shift and the scenes on main, unchanged


def _digest(folder: Path, names: list[str]) -> str:
    h = hashlib.sha256()
    for name in sorted(names):
        h.update(name.encode())
        h.update((folder / name).read_bytes())
    return h.hexdigest()


def test_building_the_scene_leaves_the_pack_and_every_line_it_does_not_name_byte_for_byte(
        tmp_path):
    watched = [CUTLERY / "line.json", CUTLERY / "floor.json",
               *sorted((CUTLERY / "masterdata").glob("*.json"))]
    before = {p: p.read_bytes() for p in watched}
    built = builder().build(SCENE, tmp_path / "cold-band-to-pallet")
    for path, data in before.items():
        assert path.read_bytes() == data

    everyday = tmp_path / "everyday"
    generate.generate(CUTLERY / "line.json", everyday, write_docs=False)
    untouched = [n for n in sorted(p.name for p in everyday.glob("*.csv"))
                 if not n.startswith("FORK1_")]
    assert len(untouched) > 100
    assert _digest(everyday, untouched) == _digest(built / "out", untouched)


def test_a_scene_that_names_no_pallets_gets_the_answer_key_it_always_had(tmp_path):
    built = builder().build(SCENES / "coil-out.json", tmp_path / "coil-out")
    what = json.loads((built / "answer-key.json").read_text(encoding="utf-8"))["what_happened"]
    assert "pallets" not in what and "minute_melt_back_in_band" not in what
