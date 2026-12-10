"""Quality endpoints: specs, checks, non-conformances."""

from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import func, select

from fsmes.api import export, paging
from fsmes.api.deps import ActorDep, DbDep, require
from fsmes.domain import (
    Equipment,
    Gauge,
    Material,
    NcDisposition,
    NcStatus,
    NonConformance,
    QualityCheck,
    QualitySpec,
    WorkOrder,
)
from fsmes.services import quality

router = APIRouter()


class SpecIn(BaseModel):
    material: str
    characteristic: str
    unit: str = ""
    min_value: float | None = None
    max_value: float | None = None
    #: How many pieces this characteristic is inspected at a time - the
    #: sampling plan, which is this plant's decision and not the product's.
    #: Left out, or 1, is one piece at a time and is charted as individuals
    #: and moving range, exactly as every specification written before this
    #: field existed still is. Above 1 the readings are a subgroup: the
    #: chart is X-bar and R, its points are the sample means, and readings
    #: arrive together on `POST /quality/samples`. Decision 0040.
    sample_size: int | None = None
    #: Whether this characteristic is counted rather than measured. Left out,
    #: or false, is measured and is every specification written before this
    #: field existed. True means an inspector looks at a lot and says how
    #: many were sent back: the record is an inspection count on `POST
    #: /quality/counts`, and the chart is a p chart whose limits are computed
    #: again at each point from the size of that lot. Refused together with a
    #: sample size above one or with a minimum or maximum, because a count
    #: has no readings to average and no unit of measure to be inside.
    #: Decision 0041, amending 0040.
    counted: bool | None = None


@router.get("/specs/facets")
def spec_facets(
    db: DbDep,
    material: str | None = Query(None, description="Narrow the characteristics to this material's."),
    limit: int = Query(500, ge=1, le=2000, description="How many of each to name."),
) -> dict:
    """What the Quality screen's filter selects can offer, without reading
    every specification to find out.

    A screen that builds "any material" from the whole specification list has
    fetched the whole table to draw a dropdown - which is the thing this
    endpoint exists to stop. Both lists say their total, so a select that is
    showing the first 500 of 1,240 can say so rather than looking complete.
    """
    materials = db.execute(
        select(Material.code, func.count(QualitySpec.id))
        .join(QualitySpec, QualitySpec.material_id == Material.id)
        .group_by(Material.code)
        .order_by(Material.code)
        .limit(limit)).all()
    materials_total = db.scalar(
        select(func.count(func.distinct(QualitySpec.material_id)))) or 0

    chars = select(QualitySpec.characteristic, func.count(QualitySpec.id))
    if material:
        chars = chars.join(Material, QualitySpec.material_id == Material.id).where(Material.code == material)
    chars = chars.group_by(QualitySpec.characteristic).order_by(QualitySpec.characteristic).limit(limit)

    distinct_chars = select(func.count(func.distinct(QualitySpec.characteristic)))
    if material:
        distinct_chars = distinct_chars.join(
            Material, QualitySpec.material_id == Material.id).where(Material.code == material)

    return {
        "materials": [{"code": code, "specs": n} for code, n in materials],
        "materials_total": materials_total,
        "characteristics": [{"name": name, "specs": n} for name, n in db.execute(chars).all()],
        "characteristics_total": db.scalar(distinct_chars) or 0,
        "specs_total": db.scalar(select(func.count(QualitySpec.id))) or 0,
        "material": material,
        "limit": limit,
    }


@router.get("/specs")
def list_specs(
    db: DbDep,
    material: str | None = None,
    characteristic: str | None = Query(None, description="Exactly this characteristic, on any material."),
    q: str | None = Query(None, description="Match a material code or a characteristic."),
    limit: int = paging.LimitQuery,
    offset: int = paging.OffsetQuery,
) -> dict:
    """Specifications, by material then characteristic, one page at a time.

    This used to answer with every specification the plant has. At 127 that
    was 13 KB and nobody noticed; the screens that read it - the Quality
    workspace, master data, the SPC picker - were each drawing a dropdown out
    of the whole table, which is the habit that does not survive a catalogue
    ten times the size. The envelope is the same one every other list uses,
    so a screen states its total instead of looking complete.
    """
    query = select(QualitySpec).join(Material, QualitySpec.material_id == Material.id).order_by(
        Material.code, QualitySpec.characteristic)
    if material:
        query = query.where(Material.code == material)
    if characteristic:
        query = query.where(QualitySpec.characteristic == characteristic)
    if q:
        like = f"%{q}%"
        query = query.where(Material.code.ilike(like) | QualitySpec.characteristic.ilike(like))
    rows, total = paging.paginate(db, query, limit, offset)
    return paging.page(
        [
            SpecIn(
                material=s.material.code,
                characteristic=s.characteristic,
                unit=s.unit,
                min_value=s.min_value,
                max_value=s.max_value,
                sample_size=s.sample_size,
                counted=s.counted,
            )
            for s in rows
        ],
        total, limit, offset,
    )


@router.post("/specs", status_code=201, dependencies=[require("masterdata.write")])
def create_spec(body: SpecIn, db: DbDep, actor: ActorDep) -> SpecIn:
    quality.create_spec(
        db,
        material_code=body.material,
        characteristic=body.characteristic,
        unit=body.unit,
        min_value=body.min_value,
        max_value=body.max_value,
        sample_size=body.sample_size,
        counted=body.counted,
        actor=actor,
    )
    return body


class CheckIn(BaseModel):
    material: str
    characteristic: str
    value: float
    order: str | None = None
    equipment: str | None = None
    # Which instrument took it. Left out is *not recorded*, which is a
    # different fact from a reading nothing measured, and the only honest
    # answer for a plant whose checks arrive without one.
    gauge: str | None = None


@router.post("/checks", status_code=201, dependencies=[require("quality.record")])
def record_check(body: CheckIn, db: DbDep, actor: ActorDep) -> dict:
    """Record one reading, and say what it set off.

    `spc` is the signals recording this reading tripped - a Western Electric
    rule fires on the write, not when somebody next opens the chart, and each
    signal names the hold it raised. Empty is the usual answer and means the
    process is behaving, not that nothing was checked.
    """
    check, nc, signals = quality.record_check(
        db,
        material_code=body.material,
        characteristic=body.characteristic,
        value=body.value,
        work_order_code=body.order,
        equipment_code=body.equipment,
        gauge_code=body.gauge,
        actor=actor,
    )
    return {"result": check.result, "value": check.value, "non_conformance": nc.code if nc else None,
            "gauge": body.gauge, "spc": signals}


class SampleIn(BaseModel):
    material: str
    characteristic: str
    #: Every reading of the sample, in the order they were taken. Exactly as
    #: many as the specification's `sample_size`, or the answer is 422 with
    #: both numbers in it: a mean of three charted against limits built for
    #: five is wrong in a way nobody would ever see on the screen.
    values: list[float]
    order: str | None = None
    equipment: str | None = None
    #: Which instrument took them. One gauge for the sample, because the five
    #: readings are compared with each other - a range measured half on one
    #: instrument and half on another is partly the two instruments
    #: disagreeing, and nothing downstream could tell. Left out is *not
    #: recorded*, which is a different fact from nothing having measured them.
    gauge: str | None = None


@router.post("/samples", status_code=201, dependencies=[require("quality.record")])
def record_sample(body: SampleIn, db: DbDep, actor: ActorDep) -> dict:
    """Record one sample of n pieces, whole, and say what it set off.

    For a characteristic whose specification carries a `sample_size` above
    one. The readings are stored one row each - everything that lists
    measurements or counts checks keeps telling the truth - tied together by
    a sample id, and the chart's point is their mean. So the rules run
    **once**, on that mean, and at most one hold comes out of a sample
    however many of its readings were interesting: five bottles measured
    together are one look at the process, not five.

    Answers 422 when the number of readings does not match the plan, and 400
    when the characteristic is inspected one piece at a time - that one goes
    to `POST /quality/checks`.
    """
    sample, checks, nc, signals = quality.record_sample(
        db,
        material_code=body.material,
        characteristic=body.characteristic,
        values=body.values,
        work_order_code=body.order,
        equipment_code=body.equipment,
        gauge_code=body.gauge,
        actor=actor,
    )
    values = [c.value for c in checks]
    mean = sum(values) / len(values)
    return {
        "sample": sample.id,
        "n": len(checks),
        "values": values,
        "checks": [c.id for c in checks],
        # The two figures the chart is drawn from, so a caller that posted a
        # sample does not have to compute them to know what it just plotted.
        "mean": round(mean, 4),
        "range": round(max(values) - min(values), 4),
        "results": [c.result for c in checks],
        "non_conformance": nc.code if nc else None,
        "gauge": body.gauge,
        "spc": signals,
    }


class DefectIn(BaseModel):
    """One kind of defect found in a lot, and how many of it.

    The code is the plant's own word - `low_fill`, `cap_skew`, whatever its
    inspectors actually sort rejects into - and this product does not police
    the vocabulary. It does refuse a count of nought: a defect nobody found
    is left out rather than recorded as zero of it.
    """

    code: str
    count: int


class CountIn(BaseModel):
    material: str
    characteristic: str
    #: How many units were looked at in this stretch, and how many of them
    #: were sent back. Both are the record; the share the chart plots is
    #: arithmetic on them and is not posted.
    inspected: int
    rejected: int
    #: What the plant calls the lot or stretch this count was taken on, in
    #: its own text. Required: a count nobody can tie back to product is a
    #: number with no subject.
    lot_ref: str
    #: Which defects were found, and how many of each. Left out is *not
    #: broken down*, which is a different fact from nothing having been found
    #: - the screen says which rather than drawing a clean lot. The counts
    #: may add to more than `rejected`, because one unit can carry two
    #: defects, and to less, because an inspector may code some rejects and
    #: not all of them.
    defects: list[DefectIn] | None = None
    order: str | None = None
    #: The station that did the counting. Left out is *not recorded*, which
    #: is a different fact from nobody having counted.
    equipment: str | None = None
    #: The material lot, when this plant tracks lots and this stretch is one
    #: of them. Left out is the usual answer on a plant that does not ship
    #: lots yet, and `lot_ref` above is still what the plant calls it.
    lot: str | None = None
    #: The stretch of production this count covers. Worth sending: a count
    #: without its window cannot be put beside what the line was doing, and
    #: "50 of 1200" means nothing until you know which twenty minutes.
    started_at: datetime | None = None
    ended_at: datetime | None = None


@router.post("/counts", status_code=201, dependencies=[require("quality.record")])
def record_count(body: CountIn, db: DbDep, actor: ActorDep) -> dict:
    """Record one inspection count, and say what it set off.

    For a characteristic whose specification says `counted`. One row, however
    many units were looked at: ten thousand bottles inspected is two whole
    numbers and a list of what was wrong, not ten thousand readings, and a
    row per unit was refused in decision 0027.

    The point on the chart is the share - rejected over inspected - and the
    rules run **once** on it, against this lot's own control limits. So at
    most one hold comes out of this call however many units were in the lot:
    a lot is one look at the process.

    Answers 400 when the characteristic is measured rather than counted -
    that one goes to `POST /quality/checks` or `/quality/samples` - and 400
    when more units were sent back than were looked at, because a share of a
    lot cannot be above one.
    """
    count, nc, signals = quality.record_count(
        db,
        material_code=body.material,
        characteristic=body.characteristic,
        inspected=body.inspected,
        rejected=body.rejected,
        lot_ref=body.lot_ref,
        defects=None if body.defects is None else [d.model_dump() for d in body.defects],
        work_order_code=body.order,
        equipment_code=body.equipment,
        lot_code=body.lot,
        started_at=body.started_at,
        ended_at=body.ended_at,
        actor=actor,
    )
    return {
        "count": count.id,
        "lot_ref": count.lot_ref,
        "lot": body.lot,
        # The two numbers back as they were stored, and the share they make,
        # so a caller that posted a lot does not have to compute what it just
        # plotted.
        "n": count.inspected,
        "k": count.rejected,
        "p": round(count.rejected / count.inspected, 6) if count.inspected else None,
        "defects": count.defects,
        "non_conformance": nc.code if nc else None,
        "spc": signals,
    }


#: What a date box means when it is the whole of `since` or `until`; the same
#: sentence on every list that exports (`fsmes.api.export`).
_A_DAY_IS_A_PLANT_DAY = export.A_DAY_IS_A_PLANT_DAY


def _checks_query(material, characteristic, result, order, since, until):
    """The inspection history's filters, once, for the list and its export.

    One query for both is what makes "every row the list would show" true of
    the file rather than a promise about it.
    """
    query = select(QualityCheck).order_by(QualityCheck.id.desc())
    if result:
        query = query.where(QualityCheck.result == result)
    query = export.within(query, QualityCheck.ts, since, until)
    if order:
        query = query.where(QualityCheck.work_order_id.in_(
            select(WorkOrder.id).where(WorkOrder.code == order)))
    if material or characteristic:
        query = query.join(QualitySpec)
        if characteristic:
            query = query.where(QualitySpec.characteristic == characteristic)
        if material:
            query = query.join(Material).where(Material.code == material)
    return query


def _codes(db, model, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {row.id: row.code for row in db.scalars(select(model).where(model.id.in_(ids)))}


@router.get("/checks")
def list_checks(
    db: DbDep,
    material: str | None = None,
    characteristic: str | None = None,
    result: str | None = Query(None, description="pass or fail."),
    order: str | None = Query(None, description="Only checks recorded against this work order."),
    since: str | None = Query(None, description="Taken at or after this. " + _A_DAY_IS_A_PLANT_DAY),
    until: str | None = Query(None, description="Taken at or before this. " + _A_DAY_IS_A_PLANT_DAY),
    limit: int = paging.LimitQuery,
    offset: int = paging.OffsetQuery,
) -> dict:
    """Inspection history, newest first.

    Filtering by result is the one a supervisor actually wants: a year of
    passes is not what anybody came here to read. A date range is the other
    one - "what did this shift measure" is a question about a window, and
    scrolling back through a quarter to find it is not an answer. The same
    range, with the same filters, is a spreadsheet at `/quality/checks/export.xlsx`.

    Every row says which instrument took the reading and which machine it was
    taken at, and `null` in either is *not recorded* rather than nothing. A
    control chart whose points cannot name their gauge cannot answer the first
    question anybody asks about a point: did the process move, or did the
    instrument?

    There is still no station filter. A station is recorded when the reading
    came from a machine's own tag and is absent when an operator's number
    came from somewhere else, so filtering on it would quietly drop every
    check that was taken by hand - which is somebody's decision about what a
    filtered list means, not this endpoint's guess.
    """
    query = _checks_query(material, characteristic, result, order, since, until)
    checks, total = paging.paginate(db, query, limit, offset)
    order_codes = _codes(db, WorkOrder, (c.work_order_id for c in checks))
    gauge_codes = _codes(db, Gauge, (c.gauge_id for c in checks))
    stations = _codes(db, Equipment, (c.equipment_id for c in checks))
    return paging.page(
        [
            {
                "material": c.spec.material.code,
                "characteristic": c.spec.characteristic,
                "value": c.value,
                "result": c.result,
                "checked_by": c.checked_by,
                "gauge": gauge_codes.get(c.gauge_id),
                "equipment": stations.get(c.equipment_id),
                "order": order_codes.get(c.work_order_id),
                "ts": c.ts,
            }
            for c in checks
        ],
        total, limit, offset,
    )


#: The export's columns, in order. One row per check, under this header.
EXPORT_COLUMNS = (
    "When", "Material", "Characteristic", "Value", "Unit", "Min", "Max",
    "Result", "Who", "Order", "Machine", "Gauge", "Non-conformance",
)


def _nonconformances_of(db, checks) -> dict[int, list[str]]:
    """Which hold each check led to, from the links the MES wrote down.

    Three links exist: a rule firing on the reading (`spc_signals`), the
    hold a sample opened (its evidence names the sample), and the hold one
    out-of-spec reading opened (its evidence names the check, since this
    change). A failed check from before that last link has no recorded hold,
    and the file says "not linked" for it rather than matching descriptions
    and guessing.
    """
    from fsmes.domain import SpcSignal

    if not checks:
        return {}
    ids = [c.id for c in checks]
    found: dict[int, list[str]] = {}
    nc_codes = {}
    for chunk in range(0, len(ids), 500):
        part = ids[chunk:chunk + 500]
        for signal in db.scalars(select(SpcSignal).where(
                SpcSignal.check_id.in_(part), SpcSignal.nonconformance_id.is_not(None))):
            found.setdefault(signal.check_id, []).append(signal.nonconformance_id)
    by_sample: dict[int, list[int]] = {}
    for c in checks:
        if c.sample_id:
            by_sample.setdefault(c.sample_id, []).append(c.id)
    from datetime import timedelta

    # A hold is opened in the same moment as the reading or after it, never
    # before: the oldest reading bounds the search, so an export of last
    # month does not read every hold the plant ever raised.
    first = min(c.ts for c in checks)
    for nc in db.scalars(select(NonConformance).where(
            NonConformance.evidence.is_not(None),
            NonConformance.created_at >= first - timedelta(minutes=1))):
        why = nc.evidence or {}
        if why.get("source") != "quality":
            continue
        nc_codes[nc.id] = nc.code
        if why.get("check") is not None:
            found.setdefault(why["check"], []).append(nc.id)
        for check_id in by_sample.get(why.get("sample"), []):
            found.setdefault(check_id, []).append(nc.id)
    missing = {i for ids_ in found.values() for i in ids_} - set(nc_codes)
    nc_codes |= _codes(db, NonConformance, missing)
    return {check: sorted({nc_codes[i] for i in ncs if i in nc_codes})
            for check, ncs in found.items()}


@router.get("/checks/export.xlsx", dependencies=[require("plant.read")])
def export_checks(
    db: DbDep,
    material: str | None = None,
    characteristic: str | None = None,
    result: str | None = Query(None, description="pass or fail."),
    order: str | None = Query(None, description="Only checks recorded against this work order."),
    since: str | None = Query(None, description="Taken at or after this. " + _A_DAY_IS_A_PLANT_DAY),
    until: str | None = Query(None, description="Taken at or before this. " + _A_DAY_IS_A_PLANT_DAY),
) -> Response:
    """The inspection history as a spreadsheet: every check the list would show.

    Same filters as `GET /quality/checks`, no paging: one row per check under
    a header row, oldest first, as a person reading two months down a page
    expects. Times are the plant's own wall clock, named in the header, so a
    reading at six in the morning says six in the morning.

    An empty cell is *not recorded* and never zero: a specification with no
    minimum has an empty Min, not a Min of 0. A check against no order says
    "no order", one whose machine or inspector was never recorded says "not
    recorded", and a failed check whose hold the MES did not link says "not
    linked". The row count is in the `X-Total-Count` header and in the
    filename's range, so the file states its total before anybody opens it.
    """
    from sqlalchemy.orm import selectinload

    from fsmes import identity, xlsx

    query = (_checks_query(material, characteristic, result, order, since, until)
             .order_by(None).order_by(QualityCheck.ts, QualityCheck.id)
             .options(selectinload(QualityCheck.spec).selectinload(QualitySpec.material)))
    checks = list(db.scalars(query))
    order_codes = _codes(db, WorkOrder, (c.work_order_id for c in checks))
    gauge_codes = _codes(db, Gauge, (c.gauge_id for c in checks))
    stations = _codes(db, Equipment, (c.equipment_id for c in checks))
    holds = _nonconformances_of(db, checks)
    clock = identity.clock()

    def row(c: QualityCheck) -> list:
        spec = c.spec
        result_text = c.result.value if hasattr(c.result, "value") else str(c.result)
        if holds.get(c.id):
            hold = ", ".join(holds[c.id])
        else:
            hold = "not linked" if result_text == "fail" else None
        return [
            identity.to_plant(c.ts).replace(tzinfo=None),
            spec.material.code,
            spec.characteristic,
            c.value,
            spec.unit or None,
            spec.min_value,
            spec.max_value,
            result_text,
            c.checked_by or "not recorded",
            order_codes.get(c.work_order_id) or "no order",
            stations.get(c.equipment_id) or "not recorded",
            gauge_codes.get(c.gauge_id) or "not recorded",
            hold,
        ]

    header = list(EXPORT_COLUMNS)
    header[0] = f"When ({clock.name})" if clock.name else "When"
    body = xlsx.workbook("Quality checks", header, (row(c) for c in checks))
    span = "-to-".join(part for part in ((since or "")[:10], (until or "")[:10]) if part) or "all"
    return Response(
        content=body,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="quality-checks-{span}.xlsx"',
                 "X-Total-Count": str(len(checks))},
    )


@router.get("/nonconformances")
def list_ncs(
    db: DbDep,
    status: list[NcStatus] | None = Query(
        None, description="Repeatable. A non-conformance in any of these states is returned."),
    severity: list[str] | None = Query(
        None, description="Repeatable. Only these severities, the plant's own words - "
                          "a filter, not a ranking, because the product does not know which word is worse."),
    q: str | None = Query(None, description="Match a code or a description."),
    since: str | None = Query(None, description="Raised at or after this. " + _A_DAY_IS_A_PLANT_DAY),
    until: str | None = Query(None, description="Raised at or before this. " + _A_DAY_IS_A_PLANT_DAY),
    limit: int = paging.LimitQuery,
    offset: int = paging.OffsetQuery,
) -> dict:
    """Non-conformances, newest first, one page at a time.

    The paging envelope now: after a day of a 108-station plant this list
    was two thousand rows and half a megabyte on every refresh of the
    Quality screen, and it only grows. The order it was raised on is here
    so a screen can lead somewhere from it.

    `status` is repeatable because "still open" is now three states, not one:
    a supervisor who takes a record under review must not watch it vanish out
    of the list they are working. `by_status` counts every state under the
    other filters, so a status filter can say how many each choice holds.
    """
    query = select(NonConformance).order_by(NonConformance.id.desc())
    if severity:
        query = query.where(NonConformance.severity.in_(severity))
    if q:
        like = f"%{q}%"
        query = query.where(NonConformance.code.ilike(like) | NonConformance.description.ilike(like))
    query = export.within(query, NonConformance.created_at, since, until)
    by_status = quality.nc_counts_by_status(db, query)
    if status:
        query = query.where(NonConformance.status.in_(status))
    rows, total = paging.paginate(db, query, limit, offset)
    order_ids = {nc.work_order_id for nc in rows if nc.work_order_id}
    orders = {}
    if order_ids:
        orders = {wo.id: wo.code for wo in db.scalars(select(WorkOrder).where(WorkOrder.id.in_(order_ids)))}
    return paging.page([_nc_out(nc, orders.get(nc.work_order_id)) for nc in rows],
                       total, limit, offset) | {"by_status": by_status}


#: The non-conformances as a spreadsheet: one row per hold, its whole course.
NC_EXPORT = (
    export.Column("Code", "code"),
    export.Column("Raised", "created_at", when=True),
    export.Column("Severity", "severity"),
    export.Column("Status", "status"),
    export.Column("Description", "description"),
    export.Column("Order", lambda nc: nc["order"] or "no order"),
    export.Column("Raised by", lambda nc: nc["raised_by"] or "not recorded"),
    export.Column("Reviewed by", "reviewed_by"),
    export.Column("Reviewed", "reviewed_at", when=True),
    export.Column("Disposition", "disposition"),
    export.Column("Reason", "disposition_reason"),
    export.Column("Decided by", "disposition_by"),
    export.Column("Decided", "disposition_at", when=True),
    export.Column("Closed by", "closed_by"),
    export.Column("Closed", "closed_at", when=True),
)


@router.get("/nonconformances/export.xlsx")
def export_ncs(
    db: DbDep,
    status: list[NcStatus] | None = Query(
        None, description="Repeatable. A non-conformance in any of these states is returned."),
    severity: list[str] | None = Query(
        None, description="Repeatable. Only these severities, the plant's own words - "
                          "a filter, not a ranking, because the product does not know which word is worse."),
    q: str | None = Query(None, description="Match a code or a description."),
    since: str | None = Query(None, description="Raised at or after this. " + _A_DAY_IS_A_PLANT_DAY),
    until: str | None = Query(None, description="Raised at or before this. " + _A_DAY_IS_A_PLANT_DAY),
) -> Response:
    """The non-conformances as a spreadsheet: every one the list would show.

    Same filters as `GET /quality/nonconformances`, no paging, oldest first.
    An empty cell is a step not taken yet - a hold nobody has reviewed has
    no reviewer - and never a guess at one.
    """
    rows = export.every_page(list_ncs, db=db, status=status, severity=severity, q=q, since=since, until=until)
    return export.spreadsheet("non-conformances", "Non-conformances", NC_EXPORT,
                              reversed(rows), range_=export.span(since, until))


def _nc_out(nc: NonConformance, order: str | None = None) -> dict:
    """One non-conformance, with every step it has been through.

    The history rides along rather than sitting behind a second request: a
    screen that shows a status without showing who put it there invites the
    reader to assume the system decided, and nothing here decides.
    """
    return {
        "code": nc.code,
        "description": nc.description,
        "severity": nc.severity,
        "status": nc.status,
        "created_at": nc.created_at,
        "closed_at": nc.closed_at,
        "order": order,
        "raised_by": nc.raised_by,
        "reviewed_by": nc.reviewed_by,
        "reviewed_at": nc.reviewed_at,
        "disposition": nc.disposition,
        "disposition_reason": nc.disposition_reason,
        "disposition_by": nc.disposition_by,
        "disposition_at": nc.disposition_at,
        "closed_by": nc.closed_by,
        "history": nc.history(),
        "next_steps": _next_steps(nc),
        # What the MES saw, when the MES raised it. Null for one a person
        # raised: they wrote the description, and inventing evidence for them
        # would be worse than having none.
        "evidence": nc.evidence,
    }


def _next_steps(nc: NonConformance) -> list[str]:
    """What may be done to this one next, so a screen need not re-derive the rules."""
    if nc.status is NcStatus.OPEN:
        return ["review", "disposition"]
    if nc.status is NcStatus.UNDER_REVIEW:
        return ["disposition"]
    if nc.status is NcStatus.DISPOSITIONED:
        return ["close"]
    return []


@router.get("/nonconformances/{code}")
def get_nc(code: str, db: DbDep) -> dict:
    """One non-conformance and its history."""
    nc = quality.get_nc(db, code)
    order = None
    if nc.work_order_id:
        wo = db.get(WorkOrder, nc.work_order_id)
        order = wo.code if wo else None
    return _nc_out(nc, order)


class RaiseNcIn(BaseModel):
    description: str
    severity: str | None = None
    order: str | None = None


@router.post("/nonconformances", status_code=201, dependencies=[require("quality.record")])
def raise_nc(body: RaiseNcIn, db: DbDep, actor: ActorDep) -> dict:
    """Raise a non-conformance by hand, when something is wrong that no reading shows.

    The person says what is wrong; nothing is measured and no evidence is
    written for them. Severity is checked against the plant's own list, and
    is `minor` when not given. An order code that does not exist is a 404,
    never a record raised against nothing.
    """
    description = body.description.strip()
    if not description:
        raise HTTPException(
            status_code=422,
            detail="Say what is wrong, for example how the batch is underfilled.")
    order = (body.order or "").strip() or None
    nc = quality.open_nc(
        db,
        description=description,
        severity=(body.severity or "").strip() or "minor",
        work_order_code=order,
        actor=actor,
    )
    return {"code": nc.code, "severity": nc.severity, "order": order}


class ReviewIn(BaseModel):
    #: The grade the reviewer gives it, one of the plant's severities. Left out, it keeps its own.
    severity: str | None = None


@router.post("/nonconformances/{code}/review", dependencies=[require("quality.close_nc")])
def review_nc(code: str, db: DbDep, actor: ActorDep, body: ReviewIn | None = None) -> dict:
    """Somebody has picked it up, and may grade it. Recorded against them, with the time."""
    nc = quality.review_nc(db, code, actor, severity=body.severity if body else None)
    return _nc_out(nc)


class DispositionIn(BaseModel):
    disposition: NcDisposition
    reason: str


@router.post("/nonconformances/{code}/disposition", dependencies=[require("quality.close_nc")])
def disposition_nc(code: str, body: DispositionIn, db: DbDep, actor: ActorDep) -> dict:
    """Decide what happens to the material: use as is, rework, scrap or return.

    The reason is required. A concession nobody wrote a reason for is the one
    that cannot be defended when somebody asks about it a year later.
    """
    nc = quality.disposition_nc(db, code, disposition=body.disposition, reason=body.reason, actor=actor)
    return _nc_out(nc)


@router.post("/nonconformances/{code}/close", dependencies=[require("quality.close_nc")])
def close_nc(code: str, db: DbDep, actor: ActorDep) -> dict:
    """Close it — refused until the material has been dispositioned."""
    nc = quality.close_nc(db, code, actor)
    return _nc_out(nc)


# ------------------------------------------------------------ SPC and gauges

class GaugeIn(BaseModel):
    code: str
    name: str
    kind: str = "general"
    # Left out is the plant's house answer, not a number this schema decides.
    # It was 365 here, 365 again in the service and 365 a third time in the
    # browser; now `[quality] gauge_default_interval_days` says it once.
    interval_days: int | None = None
    resolution: float | None = None
    location: str | None = None
    # How many days of warning this gauge wants before it falls due. Left out
    # is the column's own default of thirty.
    warn_days: int | None = None


class CalibrationIn(BaseModel):
    result: str
    performed_by: str
    performed_on: date | None = None
    certificate: str | None = None
    notes: str | None = None


@router.get("/spc/{material}/{characteristic}")
def spc(material: str, characteristic: str, db: DbDep,
        limit: int | None = Query(
            None, description="How many readings back to look. The plant's own "
                              "`[quality] spc_history` when it is left out.")) -> dict:
    """A control chart with capability and what fired, in the shape this
    characteristic asks for.

    Control limits come from the process's own variation, not the tolerance.
    A process can sit inside spec while drifting badly, and a chart drawn
    against the specification will never show it.

    `kind` says which chart this is, in one word, so nothing downstream has
    to infer it from which keys are present:

    * `imr` - one piece at a time. Two halves, under `points` and
      `moving_range`: whether a reading is where it should be, and whether
      the gap between consecutive readings is.
    * `xbar_r` - a sample of n pieces. The points are the sample means and
      the lower half, `range_chart`, is the spread inside each sample.
    * `p` - a characteristic the plant counts rather than measures. Each
      point is one inspected lot with its own `n`, `k` and `p`, and **its own
      control limits**, because the limits depend on how many units that lot
      covered. Only rule 1 runs; `rules_not_run` and its note say which rules
      do not and why, and `capability_note` says why there is no Cpk.
      Decision 0041.
    """
    from fsmes.services import spc as spc_service

    return spc_service.chart(db, material, characteristic, limit)


@router.get("/spc/{material}/{characteristic}/point/{check_id}")
def spc_point(
    material: str, characteristic: str, check_id: int, db: DbDep,
    before_minutes: float = Query(
        None, gt=0, le=1440,
        description="How many minutes of the station's process values to read "
                    "before the reading. Ten when it is left out."),
    after_minutes: float = Query(
        None, ge=0, le=1440,
        description="How many minutes after it. Two when it is left out."),
    neighbour_hours: float = Query(
        None, gt=0, le=24,
        description="How far either side to look for the same characteristic "
                    "measured by another gauge. One hour when it is left out."),
) -> dict:
    """Why is this reading where it is — the records behind one point.

    The gauge that took it and its calibration state; the same characteristic
    by every other gauge in the hour either side; the station's analogs over
    the window with the reading marked; what the machine was doing and what it
    had just come out of; and the stops, maintenance orders and findings in
    that window. Every block says how much of its window was watched, and the
    three that are lists of records say that they have no such figure.

    No model, and nothing recomputed: the control limits are the chart's, the
    trends are `/analysis/tag`'s, the timeline is `/analysis/timeline`'s and
    the gauge's due date is the register's.
    """
    from fsmes.services import spc_point as dossier

    asked = {
        name: value for name, value in (
            ("before_minutes", before_minutes),
            ("after_minutes", after_minutes),
            ("neighbour_hours", neighbour_hours),
        ) if value is not None
    }
    return dossier.dossier(db, material, characteristic, check_id, **asked)


@router.get("/spc/{material}/{characteristic}/sample/{sample_id}")
def spc_sample(
    material: str, characteristic: str, sample_id: int, db: DbDep,
    before_minutes: float = Query(
        None, gt=0, le=1440,
        description="How many minutes of the station's process values to read "
                    "before the FIRST reading of the sample. Ten when it is "
                    "left out."),
    after_minutes: float = Query(
        None, ge=0, le=1440,
        description="How many minutes after the last of them. Two when it is "
                    "left out."),
    neighbour_hours: float = Query(
        None, gt=0, le=24,
        description="How far either side to look for the same characteristic "
                    "measured by another gauge. One hour when it is left out."),
) -> dict:
    """Why is this sample where it is — the records behind one point of an X-bar chart.

    The same question `/point/{check_id}` answers, of a point that is an
    average rather than a reading. Two things differ: the n readings behind the
    point come with it - each one's distance from the sample's own mean, and
    which of them is furthest out - and the window is the stretch those n
    readings span plus the minutes before, with every one of them marked on
    each trend. Everything else is the same block: the gauge and its
    calibration, the same characteristic by every other gauge in the hour
    either side, what the machine was doing and what it had just come out of,
    and the stops, maintenance orders and findings in that window.

    No model, and nothing recomputed: both halves' limits are the chart's.
    """
    from fsmes.services import spc_point as dossier

    asked = {
        name: value for name, value in (
            ("before_minutes", before_minutes),
            ("after_minutes", after_minutes),
            ("neighbour_hours", neighbour_hours),
        ) if value is not None
    }
    return dossier.sample_dossier(db, material, characteristic, sample_id, **asked)


@router.get("/spc/{material}/{characteristic}/lot/{count_id}")
def spc_lot(
    material: str, characteristic: str, count_id: int, db: DbDep,
    before_minutes: float = Query(
        None, gt=0, le=1440,
        description="How many minutes of the station's process values to read "
                    "before the stretch this count covers. Ten when it is "
                    "left out."),
    after_minutes: float = Query(
        None, ge=0, le=1440,
        description="How many minutes after the end of the stretch. Two when "
                    "it is left out."),
) -> dict:
    """Why is this lot where it is — the records behind one point of a p chart.

    The same question `/point/{check_id}` answers, of a point that is a share
    rather than a reading. What is different is what the reader came for:
    **which defects** were found in this lot, in the plant's own codes, with
    the two totals that can differ from the number sent back both named. Then
    the lot's own limits off the chart, the firings recorded against it, and
    the station's own signals over the stretch the count covers rather than
    over an instant.

    No gauge and no capability, and both absences are said in words: nobody
    gauged this lot, and a share of units sent back is neither a measurement
    nor inside a tolerance.
    """
    from fsmes.services import spc_point as dossier

    asked = {
        name: value for name, value in (
            ("before_minutes", before_minutes),
            ("after_minutes", after_minutes),
        ) if value is not None
    }
    return dossier.lot_dossier(db, material, characteristic, count_id, **asked)


@router.get("/gauges")
def gauges(
    db: DbDep,
    status: str | None = Query(None, description="in_service, out_of_service or lost."),
    overdue: bool | None = Query(None, description="Only gauges out of calibration (true) or in it (false)."),
    q: str | None = Query(None, description="Match a gauge code, name or location."),
) -> dict:
    """The gauge register, and which are out of calibration.

    The verdict and the overdue count are the whole register's, whatever the
    filter: a filtered view of the gauges must not change what the plant is
    told about its calibration state."""
    from fsmes.services import gauges as gauge_service

    register = gauge_service.register_list(db)
    rows = register["gauges"]
    if status:
        rows = [g for g in rows if g.get("status") == status]
    if overdue is not None:
        rows = [g for g in rows if bool(g.get("overdue")) == overdue]
    if q:
        needle = q.lower()
        rows = [g for g in rows
                if needle in f"{g.get('code', '')} {g.get('name', '')} {g.get('location') or ''}".lower()]
    return {**register, "gauges": rows, "gauges_total": len(register["gauges"])}


@router.post("/gauges", status_code=201, dependencies=[require("masterdata.write")])
def register_gauge(body: GaugeIn, db: DbDep, actor: ActorDep) -> dict:
    from fsmes.services import gauges as gauge_service

    gauge = gauge_service.register(
        db, code=body.code, name=body.name, kind=body.kind,
        interval_days=body.interval_days, resolution=body.resolution,
        location=body.location, warn_days=body.warn_days, actor=actor)
    return {"code": gauge.code, "next_due": gauge_service.due_on(gauge),
            "interval_days": gauge.interval_days, "warn_days": gauge.warn_days}


@router.post("/gauges/{code}/calibrate", dependencies=[require("quality.close_nc")])
def calibrate(code: str, body: CalibrationIn, db: DbDep, actor: ActorDep) -> dict:
    """Record a calibration.

    A gauge found out of tolerance comes off the floor, and the response lists
    the measurements it invalidated - a plant that cannot bound that ends up
    quarantining far more than it needs to.
    """
    from fsmes.services import gauges as gauge_service

    return gauge_service.calibrate(
        db, code, result=body.result, performed_by=body.performed_by,
        performed_on=body.performed_on, certificate=body.certificate,
        notes=body.notes, actor=actor)


@router.get("/gauges/{code}/impact")
def gauge_impact(code: str, db: DbDep) -> dict:
    """Everything this gauge measured since its last calibration."""
    from fsmes.services import gauges as gauge_service

    return gauge_service.impact(db, code)


@router.get("/gauges/{code}/resolution")
def gauge_resolution(code: str, tolerance: float, db: DbDep) -> dict:
    """Can this gauge judge this tolerance? The rule of ten."""
    from fsmes.services import gauges as gauge_service

    return gauge_service.resolution_check(db, code, tolerance)
