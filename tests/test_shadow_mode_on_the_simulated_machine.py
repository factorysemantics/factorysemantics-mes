"""Shadow mode against the package's own simulated machine, end to end.

The tests in `test_shadow_mode.py` hold each path with a stand-in node. This
one stands up the twin's simulator - a real OPC UA server, with a writable
order code and a writable temperature setpoint - and dials it with a real
client through the agent's own node resolution, as a plant's agent would.

Shadow mode on: a setpoint change approved and an order released, and
nothing reaches the machine. Then the plant restarts with shadow mode off,
and still nothing reaches it until a person approves again and the tag map
asks for the order code to be written.
"""

import asyncio
import contextlib
import json
import socket

import pytest
from asyncua import Client

from fsmes import config
from fsmes import db as db_module
from fsmes.integrations.opc import agent as opc_agent
from fsmes.integrations.opc import simulator
from fsmes.integrations.opc.tag_map import load_tag_map

CAT = {
    "MIX01": {
        "tags": ["State", "Temperature", "TemperatureSP"],
        "meta": {
            "Temperature": {"kind": "pv", "follows": "TemperatureSP", "writable": False},
            "TemperatureSP": {"kind": "sp", "min": 40.0, "max": 80.0, "drives": "Temperature",
                              "lag_s": 10.0, "writable": True},
        },
        "analog": "Temperature",
    }
}
BOUNDS = {"MIX01": {"TemperatureSP": {"min": 40.0, "max": 80.0}}}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _tag_map(path, *, order_tag: str | None):
    entry = {"equipment": "MIX01", "object": "MIX01", "cycle_seconds": 4.0, "extra_tags": ["TemperatureSP"]}
    if order_tag:
        entry["order_tag"] = order_tag
    path.write_text(json.dumps({"machines": [entry]}), encoding="utf-8")
    return load_tag_map(path)


def _start(monkeypatch, *, shadow: bool):
    """A fresh process's settings: shadow mode is read at start-up."""
    monkeypatch.setenv("MES_SHADOW", "true" if shadow else "false")
    config.get_settings.cache_clear()
    return config.get_settings()


@pytest.fixture()
def plant(tmp_path, monkeypatch):
    monkeypatch.setenv("MES_DATABASE_URL", f"sqlite:///{(tmp_path / 'plant.db').as_posix()}")
    monkeypatch.setenv("MES_ERP_MODE", "off")
    monkeypatch.setenv("MES_UNS_MODE", "off")
    monkeypatch.setenv("MES_OPC_ENDPOINT", f"opc.tcp://127.0.0.1:{_free_port()}/fsmes/shadow-test")
    caches = (config.get_settings, db_module.get_engine, db_module.get_sessionmaker)
    for cached in caches:
        cached.cache_clear()
    from fsmes.seed import seed_demo_plant
    from fsmes.services import workorders

    db_module.Base.metadata.create_all(db_module.get_engine())
    with db_module.session_scope() as session:
        seed_demo_plant(session)
        session.flush()
        workorders.create(session, code="WO-SHADOW-1", material_code="FG-COLA", quantity=1000)
        workorders.release(session, "WO-SHADOW-1")
    yield tmp_path
    for cached in caches:
        cached.cache_clear()


async def _order_loop_for(order_nodes: dict, seconds: float = 1.0) -> None:
    """Run the agent's order-code loop for a while; it never ends by itself."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(opc_agent._order_code_loop(order_nodes), seconds)


def test_nothing_approved_or_released_in_shadow_mode_reaches_the_simulated_machine_later(plant, monkeypatch):
    from fsmes.domain import AdjustmentStatus
    from fsmes.services import adjustments

    session_scope = db_module.session_scope

    async def run() -> None:
        settings = _start(monkeypatch, shadow=True)
        machines = _tag_map(plant / "tag_map.json", order_tag=None)
        # The simulator always serves an order code node; whether it is
        # written is the tag map's choice.
        server, _ = await simulator.build_server(settings, machines)
        async with server:
            async def connect():
                client = Client(settings.opc_endpoint)
                await client.connect()
                return client

            async def read(client, tag: str):
                idx = await client.get_namespace_index(settings.opc_namespace)
                node = await client.nodes.objects.get_child([f"{idx}:MIX01", f"{idx}:{tag}"])
                return await node.read_value()

            # --- shadow mode on: a person approves, an order is released.
            client = await connect()
            try:
                node_info, order_nodes = await opc_agent.resolve_nodes(client, machines, settings.opc_namespace)
                nodes = {(spec.equipment, tag): node for node, (spec, tag) in node_info.items()}
                assert ("MIX01", "TemperatureSP") in nodes, "the simulator serves a writable setpoint"
                assert order_nodes == {}, "no order_tag in the map, so no order code node is held"
                with session_scope() as session:
                    rec = adjustments.propose(session, equipment_code="MIX01", tag="TemperatureSP",
                                              value=55.0, rationale="cool it", cat=CAT)
                    code = rec.code
                    adjustments.approve(session, code, actor="eng")
                assert await opc_agent.write_approved_adjustments(nodes, BOUNDS, session_scope) == []
                # Even a map that opts in writes nothing in shadow mode.
                _, opted_in = await opc_agent.resolve_nodes(
                    client, _tag_map(plant / "opt_in.json", order_tag="OrderCode"), settings.opc_namespace)
                await _order_loop_for(opted_in)
                assert await read(client, "TemperatureSP") == 60.0
                assert await read(client, "OrderCode") == ""
            finally:
                await client.disconnect()

            # --- restart with shadow mode off, same tag map: still nothing.
            settings = _start(monkeypatch, shadow=False)
            client = await connect()
            try:
                node_info, order_nodes = await opc_agent.resolve_nodes(client, machines, settings.opc_namespace)
                nodes = {(spec.equipment, tag): node for node, (spec, tag) in node_info.items()}
                assert await opc_agent.write_approved_adjustments(nodes, BOUNDS, session_scope) == []
                await _order_loop_for(order_nodes)
                assert await read(client, "TemperatureSP") == 60.0, "a yes from shadow mode was written"
                assert await read(client, "OrderCode") == "", "an order code was written without the map asking"
                with session_scope() as session:
                    assert adjustments.get(session, code).status is AdjustmentStatus.PROPOSED

                # --- a person approves again: now the setpoint is written.
                with session_scope() as session:
                    adjustments.approve(session, code, actor="eng")
                assert await opc_agent.write_approved_adjustments(nodes, BOUNDS, session_scope) == [code]
                assert await read(client, "TemperatureSP") == 55.0

                # --- the tag map opts in: now the order code is written.
                _, order_nodes = await opc_agent.resolve_nodes(
                    client, _tag_map(plant / "opt_in.json", order_tag="OrderCode"), settings.opc_namespace)
                # Wait on the value, not a clock: a slow runner takes longer.
                loop = asyncio.create_task(opc_agent._order_code_loop(order_nodes))
                try:
                    deadline = asyncio.get_running_loop().time() + 30.0
                    while (await read(client, "OrderCode") != "WO-SHADOW-1"
                           and asyncio.get_running_loop().time() < deadline):
                        await asyncio.sleep(0.1)
                finally:
                    loop.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await loop
                assert await read(client, "OrderCode") == "WO-SHADOW-1"
            finally:
                await client.disconnect()

    asyncio.run(run())
