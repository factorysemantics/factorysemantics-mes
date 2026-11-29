"""Master data lookups and creation."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from fsmes.domain import (
    BomItem,
    Equipment,
    EquipmentLevel,
    Material,
    MaterialType,
    Person,
    Routing,
    RoutingOperation,
)
from fsmes.services import Conflict, Invalid, NotFound, audit


def get_material(session: Session, code: str) -> Material:
    obj = session.scalar(select(Material).where(Material.code == code))
    if obj is None:
        raise NotFound(f"material {code!r} not found")
    return obj


def descendants(session: Session, root: Equipment) -> list[Equipment]:
    """Everything under a node, at any depth, excluding the node itself.

    The hierarchy has always been arbitrarily deep in the schema and exactly
    two levels deep in practice: every reader did one `parent_id ==` hop and
    called it done. That works for line→machine and silently loses every
    machine the day someone models line→cell→machine, which is how a real
    plant with six lines is actually laid out.

    Breadth-first in Python rather than a recursive CTE: the tree is tens of
    rows, not thousands, and SQLite and PostgreSQL disagree about enough CTE
    syntax that portability is worth more here than one query.
    """
    found: list[Equipment] = []
    seen = {root.id}
    frontier = [root.id]
    while frontier:
        children = list(session.scalars(
            select(Equipment)
            .where(Equipment.parent_id.in_(frontier))
            .order_by(Equipment.code)))
        frontier = []
        for child in children:
            if child.id in seen:          # a cycle would otherwise hang the plant
                continue
            seen.add(child.id)
            found.append(child)
            frontier.append(child.id)
    return found


def work_units_under(session: Session, root: Equipment) -> list[Equipment]:
    """The machines beneath a line — through cells, groups, whatever a site
    put in between. Machines on the floor only: a retired one keeps its
    history but is not one of the line's machines any more."""
    retired = set(session.scalars(select(Equipment.id).where(Equipment.retired_at.is_not(None))))
    return [eq for eq in descendants(session, root)
            if eq.level == EquipmentLevel.WORK_UNIT and eq.id not in retired]


def on_the_floor():
    """The predicate for "a machine this plant has now": a work unit that
    has not been retired. Every list of the plant's machines uses it, so the
    Floor, `watching` and the machine count cannot disagree."""
    return (Equipment.level == EquipmentLevel.WORK_UNIT) & Equipment.retired_at.is_(None)


def retire_equipment(session: Session, code: str, *, reason: str, at, actor: str) -> bool:
    """Take a machine off the floor, keeping every row of its history.
    Audited. False, and nothing written, when it was already retired."""
    machine = get_equipment(session, code)
    if machine.retired_at is not None:
        return False
    machine.retired_at, machine.retired_reason = at, reason[:200]
    audit.record(session, actor=actor, action="equipment.retired", entity_type="equipment",
                 entity_id=code, before=None, after={"retired_at": at.isoformat(),
                                                     "reason": machine.retired_reason})
    return True


def return_equipment(session: Session, code: str, *, reason: str, actor: str) -> bool:
    """Put a retired machine back on the floor. Audited. False, and nothing
    written, when it was on the floor already."""
    machine = get_equipment(session, code)
    if machine.retired_at is None:
        return False
    before = {"retired_at": machine.retired_at.isoformat(), "reason": machine.retired_reason}
    machine.retired_at = machine.retired_reason = None
    audit.record(session, actor=actor, action="equipment.returned", entity_type="equipment",
                 entity_id=code, before=before, after={"reason": reason})
    return True


def position(machine: Equipment) -> tuple[float, float, float | None, float | None] | None:
    """Where a machine stands, as held: (x, y, z, heading) in metres and
    degrees, or None when nobody has said. x and y are both needed to place
    it; z (its height) and the heading may be unknown on their own."""
    if machine.pos_x is None or machine.pos_y is None:
        return None
    return machine.pos_x, machine.pos_y, machine.pos_z, machine.heading


def place_equipment(session: Session, code: str, *, x: float, y: float,
                    z: float | None = None, heading: float | None = None,
                    actor: str) -> bool:
    """Hold where a machine stands: x and y across the floor and z its
    height, in metres, and its heading in degrees clockwise seen from above.
    Audited. False, and nothing written, when it already stands there (to
    the centimetre and the tenth of a degree, which is as fine as any
    floor plan is drawn)."""
    machine = get_equipment(session, code)
    after = (round(x, 2), round(y, 2), None if z is None else round(z, 2),
             None if heading is None else round(heading % 360.0, 1))
    if position(machine) == after:
        return False
    before = position(machine)
    machine.pos_x, machine.pos_y, machine.pos_z, machine.heading = after
    keys = ("x", "y", "z", "heading")
    audit.record(session, actor=actor, action="equipment.placed", entity_type="equipment",
                 entity_id=code, before=dict(zip(keys, before, strict=True)) if before else None,
                 after=dict(zip(keys, after, strict=True)))
    return True


def pick_machine(session: Session, operation) -> int:
    """Which machine runs an operation that names a whole cell.

    Deterministic by code, not "whatever the database returned first", so two
    identical orders plan identically and a test can assert an answer. This
    is the placeholder for real late-binding dispatch: a plant with
    interchangeable machines wants the one that is free at the time, which
    needs the schedule, not master data.
    """
    centre = operation.work_center
    if centre is None:
        raise Invalid(
            f"operation {operation.seq} names neither a machine nor a work centre")
    members = work_units_under(session, centre)
    if not members:
        raise Invalid(
            f"work centre {centre.code!r} has no machines, so operation "
            f"{operation.seq} has nowhere to run")
    return min(members, key=lambda eq: eq.code).id


def machine_of(equipment: Equipment) -> Equipment:
    """The machine a node is part of: itself for a machine or anything above
    one, and for a part of a machine (an equipment module - a heater band on
    a mould's barrel, a robot in a cell) the work unit it hangs under, however
    deep. A part whose tree reaches no machine answers with itself.

    The question every screen about a machine asks of a row on one of its
    parts: a repair order on band 2 is work on the mould, the mould is what
    stops, and the mould is what the station screen and the line show.
    """
    if equipment.level != EquipmentLevel.EQUIPMENT_MODULE:
        return equipment
    node: Equipment | None = equipment.parent
    seen = {equipment.id}
    while node is not None and node.id not in seen:
        if node.level == EquipmentLevel.WORK_UNIT:
            return node
        seen.add(node.id)
        node = node.parent
    return equipment


def parts_of(session: Session, machine: Equipment) -> list[Equipment]:
    """The parts of a machine that are things of their own (equipment modules
    under it), by code. None for a machine nobody broke into parts."""
    return [eq for eq in descendants(session, machine)
            if eq.level == EquipmentLevel.EQUIPMENT_MODULE]


def with_parts(session: Session, machine: Equipment) -> list[int]:
    """The machine's id and its parts' ids: what a question about "the work on
    this machine" filters on, so an order raised on one of its heater bands
    is on the mould's list too."""
    return [machine.id, *(eq.id for eq in parts_of(session, machine))]


def what_it_is(equipment: Equipment) -> str:
    """How a row on a node reads to a person: the node's name, and for a part
    the machine it is part of - "Heater band 2, FORK1 Mold"."""
    machine = machine_of(equipment)
    return equipment.name if machine is equipment else f"{equipment.name}, {machine.name}"


def work_center_of(session: Session, equipment: Equipment) -> Equipment | None:
    """The line a machine belongs to, however deep it sits beneath it.

    The upward counterpart of `work_units_under`: a machine in a cell in a
    line answers with the line. Returns None for a machine hanging outside
    any work centre, which is a real state and not an error.
    """
    node: Equipment | None = equipment
    seen = set()
    while node is not None and node.id not in seen:
        if node.level == EquipmentLevel.WORK_CENTER:
            return node
        seen.add(node.id)
        node = node.parent
    return None


def work_center_in(nodes: dict[int, Equipment], node: Equipment | None) -> Equipment | None:
    """`work_center_of` over an equipment tree already read into `nodes`
    ({id: row}): the form a rollup over the whole plant uses, so that it
    costs one read of `equipment` and not a relationship load per row.
    """
    seen: set[int] = set()
    while node is not None and node.id not in seen:   # a loop would hang the plant
        if node.level == EquipmentLevel.WORK_CENTER:
            return node
        seen.add(node.id)
        node = nodes.get(node.parent_id) if node.parent_id else None
    return None


def cost_center(session: Session, equipment: Equipment) -> str | None:
    """The cost center this machine's work is accounted to.

    Inherited: a machine with none takes its cell's, a cell with none takes
    its line's. A plant therefore sets it once per line and overrides only
    where accounting genuinely differs, which is how cost centers are
    maintained in every ERP this will talk to.
    """
    holder = cost_center_holder(session, equipment)
    return holder.cost_center if holder is not None else None


def cost_center_holder(session: Session, equipment: Equipment) -> Equipment | None:
    """The node whose own cost center `cost_center` resolves to: the machine
    itself, or the nearest ancestor that has one; None when nobody up the
    tree has said. Setup shows a heater band's as "from <the line>"."""
    node: Equipment | None = equipment
    seen = set()
    while node is not None and node.id not in seen:
        if node.cost_center:
            return node
        seen.add(node.id)
        node = node.parent
    return None


def who_pays(session: Session, node: Equipment) -> dict:
    """Who pays for work on a machine or a part, as every screen says it:
    the cost center it bills to, and the name of the node that cost center
    is inherited from (None when it is the node's own, or when nobody up the
    tree has said - then `cost_center` is None too). The 3D view's panel and
    a maintenance order both read it here, so they cannot disagree."""
    holder = cost_center_holder(session, node)
    return {
        "cost_center": holder.cost_center if holder is not None else None,
        "cost_center_from": holder.name if holder is not None and holder is not node else None,
    }


def get_equipment(session: Session, code: str) -> Equipment:
    obj = session.scalar(select(Equipment).where(Equipment.code == code))
    if obj is None:
        raise NotFound(f"equipment {code!r} not found")
    return obj


def _ensure_unique(session: Session, model, code: str) -> None:
    if session.scalar(select(model).where(model.code == code)):
        raise Conflict(f"{model.__tablename__} code {code!r} already exists")


def create_equipment(
    session: Session,
    *,
    code: str,
    name: str,
    level: EquipmentLevel,
    parent_code: str | None = None,
    ideal_cycle_seconds: float | None = None,
    cost_center: str | None = None,
    actor: str = "system",
) -> Equipment:
    _ensure_unique(session, Equipment, code)
    parent = get_equipment(session, parent_code) if parent_code else None
    obj = Equipment(code=code, name=name, level=level, parent=parent, ideal_cycle_seconds=ideal_cycle_seconds,
                    cost_center=cost_center)
    session.add(obj)
    session.flush()
    audit.record(
        session,
        actor=actor,
        action="equipment.created",
        entity_type="equipment",
        entity_id=code,
        after={"name": name, "level": level.value, "parent": parent_code},
    )
    return obj


def set_cost_center(session: Session, code: str, cost_center: str | None, *,
                    actor: str) -> bool:
    """Give a node a cost center of its own, or clear it so it inherits its
    parent's again. Audited. False, and nothing written, when it already
    says that. A code of 1 to 40 characters, never an amount."""
    equipment = get_equipment(session, code)
    after = (cost_center or "").strip() or None
    if after is not None and len(after) > 40:
        raise Invalid("a cost center is a code of at most 40 characters")
    if equipment.cost_center == after:
        return False
    before = equipment.cost_center
    equipment.cost_center = after
    audit.record(session, actor=actor, action="equipment.cost_center",
                 entity_type="equipment", entity_id=code,
                 before={"cost_center": before}, after={"cost_center": after})
    return True


def change_equipment(session: Session, code: str, changes: dict, *, actor: str) -> list[str]:
    """What Setup's equipment form changes on a node that exists: its own cost
    center (`cost_center`; empty clears it back to inheriting) and where it
    stands (`x`, `y`, `z` in plant metres; x and y together). Only the keys
    given are touched. Returns what changed, by name; each change is audited.
    """
    get_equipment(session, code)
    changed: list[str] = []
    if "cost_center" in changes and set_cost_center(session, code, changes["cost_center"], actor=actor):
        changed.append("cost_center")
    if any(k in changes for k in ("x", "y", "z")):
        x, y = changes.get("x"), changes.get("y")
        if x is None or y is None:
            raise Invalid("a place needs both x and y, in metres")
        held = position(get_equipment(session, code))
        heading = held[3] if held else None
        if place_equipment(session, code, x=float(x), y=float(y),
                           z=None if changes.get("z") is None else float(changes["z"]),
                           heading=heading, actor=actor):
            changed.append("position")
    return changed


def create_material(
    session: Session,
    *,
    code: str,
    name: str,
    unit: str = "ea",
    type: MaterialType = MaterialType.RAW,
    counted_in_pieces: bool = False,
    actor: str = "system",
) -> Material:
    """Define a material.

    `counted_in_pieces` says whether a pallet certificate counts this material
    in pieces and prints a capability block for it. False by default, which is
    what every material that is not a piece gets today; the plant says which
    of its materials are, because until this flag existed the product guessed
    it from a code prefix.
    """
    _ensure_unique(session, Material, code)
    obj = Material(code=code, name=name, unit=unit, type=type,
                   counted_in_pieces=counted_in_pieces)
    session.add(obj)
    session.flush()
    audit.record(
        session,
        actor=actor,
        action="material.created",
        entity_type="material",
        entity_id=code,
        after={"name": name, "unit": unit, "type": type.value,
               "counted_in_pieces": counted_in_pieces},
    )
    return obj


def add_bom_item(
    session: Session, *, parent_code: str, component_code: str, quantity: float,
    operation_seq: int | None = None, actor: str = "system"
) -> BomItem:
    """Add a component line, optionally naming the station that consumes it.

    A line consumes different components at different stations. Recording
    which is what lets a supervisor stage the right material at the right
    machine, and what lets a recall name a station rather than an order.
    """
    parent = get_material(session, parent_code)
    component = get_material(session, component_code)
    obj = BomItem(parent=parent, component=component, quantity=quantity,
                  operation_seq=operation_seq)
    session.add(obj)
    session.flush()
    audit.record(
        session,
        actor=actor,
        action="bom.item_added",
        entity_type="material",
        entity_id=parent_code,
        after={"component": component_code, "quantity": quantity},
    )
    return obj


def create_routing(
    session: Session,
    *,
    code: str,
    name: str,
    material_code: str,
    operations: list[dict],
    actor: str = "system",
) -> Routing:
    """Define how a material is made.

    operations: [{"seq": 10, "name": "Mix", "equipment": "MIX01"}, ...]

    Each step names either `equipment` (this machine) or `work_center` (any
    machine in this cell), and may carry `setup_seconds`,
    `run_seconds_per_unit` and `labour_seconds_per_unit`. A step naming
    neither place is refused rather than stored: an operation with nowhere to
    happen is master data that will fail at dispatch, hours later, to
    somebody who did not write it.
    """
    _ensure_unique(session, Routing, code)
    material = get_material(session, material_code)
    routing = Routing(code=code, name=name, material=material)
    for op in operations:
        machine = get_equipment(session, op["equipment"]) if op.get("equipment") else None
        centre = get_equipment(session, op["work_center"]) if op.get("work_center") else None
        if machine is None and centre is None:
            raise Invalid(
                f"routing {code!r} operation {op.get('seq')}: name an "
                f"'equipment' or a 'work_center' — an operation needs "
                f"somewhere to happen")
        routing.operations.append(RoutingOperation(
            seq=op["seq"], name=op["name"],
            equipment=machine, work_center=centre,
            setup_seconds=op.get("setup_seconds"),
            run_seconds_per_unit=op.get("run_seconds_per_unit"),
            labour_seconds_per_unit=op.get("labour_seconds_per_unit"),
        ))
    session.add(routing)
    session.flush()
    audit.record(
        session,
        actor=actor,
        action="routing.created",
        entity_type="routing",
        entity_id=code,
        after={"material": material_code, "operations": [op["seq"] for op in operations]},
    )
    return routing


def create_person(session: Session, *, code: str, name: str, role: str = "operator",
                  home_equipment: str | None = None, actor: str = "system") -> Person:
    _ensure_unique(session, Person, code)
    home = get_equipment(session, home_equipment) if home_equipment else None
    obj = Person(code=code, name=name, role=role, home_equipment=home)
    session.add(obj)
    session.flush()
    audit.record(
        session,
        actor=actor,
        action="person.created",
        entity_type="person",
        entity_id=code,
        after={"name": name, "role": role,
               "home_equipment": home.code if home else None},
    )
    return obj


def get_person(session: Session, code: str) -> Person:
    obj = session.scalar(select(Person).where(Person.code == code))
    if obj is None:
        raise NotFound(f"person {code!r} not found")
    return obj


def set_home_equipment(session: Session, *, code: str, equipment: str | None,
                       actor: str = "system") -> Person:
    """Say where somebody normally works, or say that the plant does not know.

    `equipment` is a work center or a station code; None clears it, and
    clearing is a real edit rather than a gap - a plant that has stopped
    knowing where somebody works should be able to say so, and the rollups
    will then count them as unattributed out loud.

    This changes nothing about what the person may do. It is not a role and
    no capability reads it; it is the grouping "which work centre asks which
    questions" needs, and the audit row says who set it so a person can see
    that somebody did.
    """
    person = get_person(session, code)
    home = get_equipment(session, equipment) if equipment else None
    before = person.home_equipment
    person.home_equipment = home
    session.flush()
    audit.record(
        session,
        actor=actor,
        action="person.home_equipment_set",
        entity_type="person",
        entity_id=code,
        before={"home_equipment": before.code if before else None},
        after={"home_equipment": home.code if home else None},
    )
    return person


def home_work_centers(session: Session) -> dict[str, str | None]:
    """{person code: the work centre they are grouped under, or None}.

    One read of `personnel` and one of `equipment` for the whole plant,
    because the alternative is a relationship load per row and a rollup over
    a hundred people should not be a hundred queries.

    A home station answers with the line above it; a home work centre
    answers with itself; a station hanging outside any work centre answers
    with None, which is the same *not attributed* as having no home at all.
    A rollup counts both rather than inventing a line for them.
    """
    nodes = {eq.id: eq for eq in session.scalars(select(Equipment))}

    def centre(node_id: int | None) -> str | None:
        line = work_center_in(nodes, nodes.get(node_id) if node_id else None)
        return line.code if line else None

    return {p.code: centre(p.home_equipment_id) for p in session.scalars(select(Person))}


def material_codes(session: Session) -> dict[int, str]:
    """{id: code} for every material - the lookup a bulk walk of serial
    units needs instead of a relationship load per row."""
    return dict(session.execute(select(Material.id, Material.code)).all())
