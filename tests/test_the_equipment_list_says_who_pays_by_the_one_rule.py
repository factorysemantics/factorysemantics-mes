"""The equipment list says who pays by the same rule as the 3D panel and a
maintenance order: `services/masterdata.who_pays`.

Structure report 2026-12-09, F3: "who pays" was said in two shapes. The 3D
view and maintenance orders read `who_pays`; the equipment list walked
`cost_center_holder` itself and named the result `bills_to`/`bills_from`.
The list keeps those names - Setup and Admin read them - and now fills them
from `who_pays`, so the rule is written once.
"""

from __future__ import annotations

from pathlib import Path

from fsmes.domain import EquipmentLevel
from fsmes.services import masterdata

ROUTER = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "api" / "routers" / "masterdata.py"


def test_the_router_walks_no_tree_of_its_own():
    source = ROUTER.read_text(encoding="utf-8")
    assert "cost_center_holder" not in source
    assert "masterdata.who_pays(" in source


def test_bills_to_and_from_are_what_who_pays_says_for_own_inherited_and_none(session, admin):
    line = masterdata.get_equipment(session, "MIX01").parent   # what the mixer sits in
    line.cost_center = "CC-LINE"
    masterdata.create_equipment(session, code="MIX01_BandOwn", name="Band with its own",
                                level=EquipmentLevel.EQUIPMENT_MODULE, parent_code="MIX01")
    masterdata.create_equipment(session, code="MIX01_BandInherits", name="Band that inherits",
                                level=EquipmentLevel.EQUIPMENT_MODULE, parent_code="MIX01")
    masterdata.get_equipment(session, "MIX01_BandOwn").cost_center = "CC-BAND"
    session.commit()

    listed = {e["code"]: e for e in admin.get("/masterdata/equipment").json()}
    for code in ("MIX01_BandOwn", "MIX01_BandInherits", "MIX01", line.code):
        pays = masterdata.who_pays(session, masterdata.get_equipment(session, code))
        assert (listed[code]["bills_to"], listed[code]["bills_from"]) == \
            (pays["cost_center"], pays["cost_center_from"]), code
    assert listed["MIX01_BandInherits"]["bills_to"] == "CC-LINE"
    assert listed["MIX01_BandOwn"]["bills_from"] is None

    nobody = [e for e in listed.values() if e["bills_to"] is None]
    assert nobody and all(e["bills_from"] is None for e in nobody)
