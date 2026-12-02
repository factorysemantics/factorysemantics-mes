"""Status and stop on a plant the ownership gate refuses: true, and a way out.

On 2026-12-02 a Windows PC upgraded from 0.3.1 to 0.6.0 had its own plant
refused by the gate. `fsmes demo bottling status` then said "bottling is not
running: none of the 5 processes it started last time is alive" and, under
it, listed the reader and the dashboard as still alive. The sentence counted
every process; the list showed the live ones; the branch that says "alive"
was only ever taken for a plant the gate owned. And `fsmes demo bottling
stop`, which passes `--force`, printed the gate's refusal and stopped nothing
- `--force` never gets past ownership, by design.

So a plant the gate refuses, with processes alive, is said as it is - not
owned, these are alive - and both status and a refused stop name the command
that ends them on this PC, which works in that state because it does not go
through the gate. Whether the processes are the plant's at all is checked
against when each started (`fsmes.plant._recorded_alive`).
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from fsmes import firstrun
from fsmes import plant as plants

REFUSED = ("bottling was created on pc-of-pjq by pjq; this is pc-of-pjq as Pjq. A local "
           "plant is managed from the machine and the account that made it.")


def a_refused_plant(*alive: int) -> firstrun.Look:
    """Five processes, the two given ones alive, and the gate's refusal."""
    roles = ("the OPC server the machines answer on",
             "the reader that writes the machines into the MES",
             "the dashboard and the API", "the simulated floor", "the log sink")
    pids = (4100, 4200, 4300, 4400, 4500)
    return firstrun.Look(
        name="bottling", owned=False, local=True, answering=False,
        url="http://127.0.0.1:8010", why=REFUSED,
        processes=tuple(plants.Recorded(pid, pid in alive, role, "")
                        for pid, role in zip(pids, roles, strict=True)))


def test_status_never_says_none_is_alive_over_a_list_of_live_processes():
    said = "\n".join(firstrun.what_status_should_say(a_refused_plant(4200, 4300)))

    assert "none of the" not in said
    assert "2 of its 5 processes are still alive" in said
    assert "still alive: the reader that writes the machines into the MES (pid 4200)" in said
    assert "still alive: the dashboard and the API (pid 4300)" in said


def test_status_of_a_refused_plant_says_why_and_how_to_end_what_is_alive():
    said = "\n".join(firstrun.what_status_should_say(a_refused_plant(4200, 4300)))

    assert "does not own bottling" in said and REFUSED.splitlines()[0] in said
    assert firstrun.by_hand([4200, 4300]) in said
    assert "fsmes demo bottling stop" not in said, (
        "the stop goes through the same gate, so naming it here is naming a dead end")


def test_the_command_that_ends_them_is_this_platforms_own():
    said = firstrun.by_hand([4200, 4300])
    if sys.platform == "win32":
        assert said.startswith("Stop-Process -Id 4200,4300")
    else:
        assert said == "kill 4200 4300"


def test_none_is_alive_is_said_only_when_none_is():
    said = firstrun.what_status_should_say(a_refused_plant())
    assert "none of the 5 processes it started last time is alive" in said[0]
    assert not any("still alive" in line for line in said)


def test_a_refused_stop_names_what_is_still_alive_and_the_command_that_ends_it():
    said = "\n".join(firstrun.what_a_refused_stop_leaves(a_refused_plant(4200, 4300)))

    assert "(pid 4200)" in said and "(pid 4300)" in said
    assert firstrun.by_hand([4200, 4300]) in said


def test_a_refused_stop_with_nothing_alive_adds_nothing():
    assert firstrun.what_a_refused_stop_leaves(a_refused_plant()) == []


def test_a_start_on_a_refused_plant_with_processes_alive_says_so_before_launching(
        monkeypatch, tmp_path):
    monkeypatch.setattr(firstrun, "look", lambda *a, **k: a_refused_plant(4300))
    said = "\n".join(firstrun.in_the_way("bottling", tmp_path, data_dir=tmp_path))

    assert said.startswith("  not starting bottling:")
    assert firstrun.by_hand([4300]) in said


# ------------------------------------------------- is a recorded pid the plant's


def test_a_process_that_started_after_its_pid_file_was_written_is_not_the_one_it_names(
        monkeypatch):
    monkeypatch.setattr(plants, "_alive", lambda pid: True)
    written = 1_000_000.0
    monkeypatch.setattr(plants, "_started_at", lambda pid: written + 3600)
    assert not plants._recorded_alive(4300, written), (
        "another program holding the number now: not the plant, not to be stopped")

    monkeypatch.setattr(plants, "_started_at", lambda pid: written - 2)
    assert plants._recorded_alive(4300, written)


def test_where_the_start_time_cannot_be_read_alive_is_alive(monkeypatch):
    monkeypatch.setattr(plants, "_alive", lambda pid: True)
    monkeypatch.setattr(plants, "_started_at", lambda pid: None)
    assert plants._recorded_alive(4300, 1_000_000.0)


def test_a_pid_file_naming_a_process_started_since_reads_as_nothing_alive_on_windows(tmp_path):
    """Real processes, on every runner. On Windows the newer one is not the
    plant's; elsewhere the start time is not asked, and both are alive."""
    import os

    before = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        time.sleep(0.5)
        pids = tmp_path / "bottling.pids"
        pids.write_text(str(before.pid), encoding="utf-8")
        assert plants.pids_in(tmp_path, "bottling") == [before.pid], (
            "a process started before its pid file was written is the one it names")

        since = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        try:
            pids.write_text(str(since.pid), encoding="utf-8")
            an_hour_ago = time.time() - 3600
            os.utime(pids, (an_hour_ago, an_hour_ago))
            found = plants.pids_in(tmp_path, "bottling")
            assert found == ([] if sys.platform == "win32" else [since.pid])
        finally:
            since.kill()
            since.wait(timeout=30)
    finally:
        before.kill()
        before.wait(timeout=30)


# ------------------------------------------ a folder made on another PC, copied over
#
# The cause on 2026-12-02: the home's ownership record named a host and a user
# that were both not that PC's, because the folder had been made on another PC
# and come over with its files. The gate refused, correctly, and stays as it
# is. What was missing was the sentence: where the folder was made, where this
# is, and the way on that works - a new folder - with the old one untouched.


def a_copied_plant(*alive: int, host: str = "another-pc") -> firstrun.Look:
    seen = a_refused_plant(*alive)
    from dataclasses import replace
    return replace(seen, made_elsewhere=(host, "somebody-else", "pc-of-pjq", "pjq"),
                   home=Path("/home/pjq/fsmes"))


def test_status_start_and_stop_on_a_folder_from_another_pc_say_where_it_was_made(
        monkeypatch, tmp_path):
    copied = a_copied_plant()
    monkeypatch.setattr(firstrun, "look", lambda *a, **k: copied)
    for said in (firstrun.what_status_should_say(copied),
                 firstrun.what_a_refused_stop_leaves(copied),
                 firstrun.in_the_way("bottling", tmp_path, data_dir=tmp_path)):
        text = "\n".join(said)
        assert ("this folder was made on another-pc by somebody-else; "
                "this is pc-of-pjq as pjq; it came from another PC.") in text
        assert firstrun.fresh_start("bottling", Path("/home/pjq/fsmes-new")) in text
        assert "not touched" in text
        assert "none of the" not in text


def test_the_way_on_is_a_new_folder_never_a_take_over():
    text = "\n".join(firstrun.what_status_should_say(a_copied_plant()))
    assert f"{firstrun.HOME_ENV}=" in text or f"$env:{firstrun.HOME_ENV}" in text
    assert "--force" not in text and "take" not in text


def test_the_numbers_a_record_from_another_pc_holds_are_not_offered_to_be_ended():
    """They were that PC's processes; whatever holds them here is not this plant."""
    text = "\n".join(firstrun.what_status_should_say(a_copied_plant(4200)))
    assert "4200" not in text and firstrun.by_hand([4200]) not in text


def test_made_by_another_account_on_this_pc_lists_what_is_alive_and_how_to_end_it():
    text = "\n".join(firstrun.what_status_should_say(a_copied_plant(4200, host="pc-of-pjq")))
    assert "it was made by another account on this PC" in text
    assert "(pid 4200)" in text and firstrun.by_hand([4200]) in text


def test_the_folder_variable_named_is_the_one_the_demo_reads():
    from fsmes import standalone
    assert firstrun.HOME_ENV == standalone.HOME_ENV
