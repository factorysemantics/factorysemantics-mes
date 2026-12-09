"""A maintenance order's answer is built in `services/maintenance`, and the
API returns exactly that.

Structure report 2026-12-09, F4: the maintenance router sat at its
ceiling (556 lines), most of it `_order_out`, the order's shape, which reads
the machine, the place and who pays - a service's work. It is now
`maintenance.order_out`, with `maintenance.people_names` beside it, and the
router calls them. `/parts` stays in the router, where
`test_the_part_used_box_offers_the_erps_own_parts_list.py` patches its
`get_settings`.
"""

from __future__ import annotations

from pathlib import Path

from fsmes.services import maintenance

ROUTER = Path(__file__).resolve().parents[1] / "src" / "fsmes" / "api" / "routers" / "maintenance.py"


def test_the_router_builds_no_order_of_its_own():
    source = ROUTER.read_text(encoding="utf-8")
    assert "def _order_out" not in source and "def _names" not in source
    assert "maintenance.order_out(" in source


def test_what_the_api_answers_is_what_the_service_shapes(session, admin):
    raised = admin.post("/maintenance/corrective",
                        json={"equipment": "MIX01", "summary": "Agitator seal weeping"})
    assert raised.status_code == 201, raised.text
    code = raised.json()["code"]

    listed = admin.get("/maintenance/orders?equipment=MIX01").json()["items"]
    [row] = [o for o in listed if o["code"] == code]

    session.expire_all()
    shaped = maintenance.order_out(session, maintenance.get(session, code),
                                   maintenance.people_names(session))

    assert set(shaped) == set(row)
    same = ("code", "equipment", "machine", "on", "kind", "status", "summary", "pays", "needs_stop")
    assert {k: shaped[k] for k in same} == {k: row[k] for k in same}
