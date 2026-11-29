"""A maintenance request says who pays for it (2026-11-29).

The 3D view's panel says which cost center a heater band bills to and from
where (#341); its link opens Maintenance > Work, where the request did not
say it. Every order the maintenance API returns now carries `pays`, worked
out when it is read from the order's machine or part by the rule the panel
uses (`services/masterdata.who_pays`). Nothing is stored on the order and no
amount is in it. The page's half is in
`test_maintenance_work_and_history_say_who_pays.py`.
"""

from __future__ import annotations

from fsmes.domain import EquipmentLevel
from fsmes.services import line, masterdata


def _band(session, code="MIX01_HeaterZone2"):
    part = masterdata.create_equipment(session, code=code, name="Heater band 2",
                                       level=EquipmentLevel.EQUIPMENT_MODULE, parent_code="MIX01")
    session.flush()
    return part


def _raise(admin, equipment, summary="Heater band 2 open circuit"):
    r = admin.post("/maintenance/corrective", json={"equipment": equipment, "summary": summary})
    assert r.status_code == 201, r.text
    return r.json()


def test_an_open_request_on_a_heater_band_says_which_cost_center_pays_and_from_where(session, admin):
    _band(session)
    mixer = masterdata.get_equipment(session, "MIX01")
    masterdata.set_cost_center(session, "MIX01", "CC-MIX01", actor="test")
    session.commit()
    raised = _raise(admin, "MIX01_HeaterZone2")
    assert raised["pays"] == {"cost_center": "CC-MIX01", "cost_center_from": mixer.name}

    work = admin.get("/maintenance/orders", params={"status": ["due", "assigned", "in_progress"]}).json()
    [row] = [o for o in work["items"] if o["code"] == raised["code"]]
    assert row["pays"] == {"cost_center": "CC-MIX01", "cost_center_from": mixer.name}


def test_the_request_and_the_3d_panel_say_the_same_payer_for_the_same_band(session, admin):
    band = _band(session)
    masterdata.set_cost_center(session, "MIX01", "CC-MIX01", actor="test")
    session.commit()
    raised = _raise(admin, "MIX01_HeaterZone2")
    panel = line._what_it_is_and_who_pays(session, band, {})
    assert raised["pays"] == {k: panel[k] for k in ("cost_center", "cost_center_from")}


def test_a_band_with_its_own_cost_center_says_it_pays_on_its_own(session, admin):
    _band(session)
    masterdata.set_cost_center(session, "MIX01_HeaterZone2", "CC-BAND", actor="test")
    session.commit()
    assert _raise(admin, "MIX01_HeaterZone2")["pays"] == {"cost_center": "CC-BAND", "cost_center_from": None}


def test_a_request_where_nobody_up_the_tree_set_a_cost_center_says_none_is_set_and_does_not_fail(session, admin):
    band = _band(session)
    session.commit()
    assert masterdata.cost_center(session, band) is None   # the demo plant sets none above the mixer
    assert _raise(admin, "MIX01_HeaterZone2")["pays"] == {"cost_center": None, "cost_center_from": None}


def test_the_closed_request_in_history_still_says_who_pays(session, admin):
    _band(session)
    masterdata.set_cost_center(session, "MIX01", "CC-MIX01", actor="test")
    session.commit()
    code = _raise(admin, "MIX01_HeaterZone2")["code"]
    assert admin.post(f"/maintenance/orders/{code}/start", json={}).status_code == 200
    done = admin.post(f"/maintenance/orders/{code}/complete", json={"findings": "band replaced"})
    assert done.status_code == 200, done.text
    history = admin.get("/maintenance/orders", params={"status": "done"}).json()
    [row] = [o for o in history["items"] if o["code"] == code]
    assert row["pays"]["cost_center"] == "CC-MIX01"


def test_who_pays_is_read_when_asked_so_a_cost_center_changed_later_shows_on_the_old_request(session, admin):
    _band(session)
    session.commit()
    code = _raise(admin, "MIX01_HeaterZone2")["code"]
    masterdata.set_cost_center(session, "MIX01", "CC-NEW", actor="test")
    session.commit()
    [row] = [o for o in admin.get("/maintenance/orders").json()["items"] if o["code"] == code]
    assert row["pays"]["cost_center"] == "CC-NEW"
