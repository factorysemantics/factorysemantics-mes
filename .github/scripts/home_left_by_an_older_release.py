#!/usr/bin/env python3
"""A home an older release left, then the upgrade: the demo and the doctor.

On 2026-12-02 a person on a Windows PC with a stock python.org Python 3.14
upgraded to the pip release, ran `fsmes demo bottling`, and was told
"[Errno 13] Permission denied" on the fleet file in his fsmes folder, right
after the line saying the pack there differed from the one the installation
ships. `fsmes doctor --out doctor.md` then refused to write its report: its
leak check found `Python314` - the folder a stock Windows install puts Python
in - in the file. CI ran Windows on 3.12 and 3.13 from the runner's own tool
cache, and never from a folder an older release had left.

This is that path, run the way he ran it, with the Python this script is run
with (on the Windows job: a python.org installer, per user, into its default
folder):

1. the release on PyPI before this wheel is installed into that Python, and
   `fsmes demo bottling` starts and stops the plant: the home he had;
2. the wheel under test is installed over it (`pip install --upgrade` is
   what a person does);
3. each way that home can refuse a write is tried - nothing, a plant the old
   install left running, the fleet file marked read-only, marked hidden, held
   open by another program, and read-only with the pack list changed - first
   against the old release's own `write_fleet` (to find which of them is the
   errno he saw), then with the new `fsmes demo bottling`, which must start
   the plant or stop with the plain message, and never print a bare errno or
   a traceback;
4. status and stop in each state that PC was in (2026-12-02, Discussion
   #366): the plant up, half of it dead, a pid file naming numbers Windows
   has since given to other programs, and the plant refused by the
   ownership gate - status must never say "none alive" over a list of live
   processes, stop must stop what is ours, leave alone what is not, and a
   refused stop must name what is alive and the command that ends it;
5. `fsmes doctor --out doctor.md` from that Python's own `Scripts` folder:
   the file is written, the leak check passed, and `Python314` is not in it.

What the old release does is printed, never asserted: it is the finding, not
the gate. What the new one does is asserted.

Usage:  python .github/scripts/home_left_by_an_older_release.py --wheel dist/<name>.whl
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

PLANT = "bottling"
HEALTH = "http://127.0.0.1:8010/health"
#: What the plain message says, in `fsmes.standalone.refused_write`.
PLAIN = "would not let this installation write"
#: What a person must never be left with.
NEVER = ("[Errno", "Traceback (most recent call last)")
AS_WORDS = {"encoding": "utf-8", "errors": "replace"}


def say(what: str) -> None:
    print(what, flush=True)


def fail(why: str) -> None:
    say(f"::error::{why}")
    sys.exit(1)


def scripts_dir() -> Path:
    """Where this Python keeps its console scripts: `Scripts` on Windows."""
    import sysconfig

    return Path(sysconfig.get_path("scripts"))


def fsmes() -> str:
    exe = scripts_dir() / ("fsmes.exe" if sys.platform == "win32" else "fsmes")
    return str(exe)


def run(cmd: list[str], env: dict, *, timeout: float = 2700) -> tuple[int, str]:
    done = subprocess.run(cmd, env=env, capture_output=True, timeout=timeout, **AS_WORDS)
    said = (done.stdout or "") + (done.stderr or "")
    for line in said.splitlines():
        say(f"    {line}")
    return done.returncode, said


def pip(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *args], check=True)


def answers() -> bool:
    try:
        with urllib.request.urlopen(HEALTH, timeout=5) as got:
            return json.loads(got.read().decode("utf-8")).get("status") == "ok"
    except (urllib.error.URLError, OSError, ValueError):
        return False


def until_it_answers(ceiling: float = 300) -> None:
    started = time.monotonic()
    while time.monotonic() - started < ceiling:
        if answers():
            say(f"  the dashboard answers, after {time.monotonic() - started:.0f} s")
            return
        time.sleep(3)
    fail(f"the dashboard did not answer within {ceiling:.0f} s")


def version() -> str:
    got = subprocess.run([sys.executable, "-c",
                          "from importlib.metadata import version; "
                          "print(version('factorysemantics-mes'))"],
                         capture_output=True, check=True, **AS_WORDS)
    return got.stdout.strip()


# ------------------------------------------------- what can stand in the way


def attrib(flag: str, file: Path) -> None:
    """Windows' own `attrib`, as a person would set it; chmod elsewhere."""
    if sys.platform == "win32":
        subprocess.run(["attrib", flag, str(file)], check=True)
    elif flag == "+r":
        file.chmod(0o444)
    elif flag == "-r":
        file.chmod(0o644)


@contextlib.contextmanager
def held_open(file: Path):
    """Another program with the file open and sharing nothing.

    What an editor that locks, a sync client or an antivirus scan can do on
    Windows: `CreateFileW` with a share mode of 0. Elsewhere there is no such
    thing, and the scenario is skipped.
    """
    if sys.platform != "win32":
        yield False
        return
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import ctypes, sys\n"
         "k = ctypes.WinDLL('kernel32', use_last_error=True)\n"
         "k.CreateFileW.restype = ctypes.c_void_p\n"
         "h = k.CreateFileW(sys.argv[1], 0x80000000, 0, None, 3, 0, None)\n"
         "print('held' if h not in (None, ctypes.c_void_p(-1).value) else "
         "f'not held {ctypes.get_last_error()}', flush=True)\n"
         "sys.stdin.read()\n", str(file)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, **AS_WORDS)
    try:
        line = holder.stdout.readline().strip()
        say(f"  the holder says: {line}")
        yield line == "held"
    finally:
        holder.stdin.close()
        holder.wait(timeout=30)


def the_old_write(home: Path, env: dict) -> str:
    """What the installed release's own `write_fleet` does with this home."""
    got = subprocess.run(
        [sys.executable, "-c",
         "import sys; from pathlib import Path; from fsmes import standalone\n"
         "try:\n    standalone.write_fleet(Path(sys.argv[1])); print('wrote it')\n"
         "except OSError as exc:\n    print(f'{type(exc).__name__}: {exc}')\n",
         str(home)], env=env, capture_output=True, timeout=120, **AS_WORDS)
    return (got.stdout or got.stderr).strip().splitlines()[-1] if (got.stdout or got.stderr) \
        else f"exit {got.returncode}"


def recorded_names(home: Path) -> None:
    """The host and user the ownership record holds, beside this Python's own."""
    import getpass
    import socket

    record = home / "data" / "ownership.toml"
    try:
        entries = tomllib.loads(record.read_text(encoding="utf-8")).get("owned") or []
    except (OSError, tomllib.TOMLDecodeError) as exc:
        say(f"  could not read {record}: {exc}")
        return
    here = (socket.gethostname(), getpass.getuser())
    for entry in entries:
        there = (entry.get("created_on_host", ""), entry.get("created_by_user", ""))
        same = there == here
        folded = [x.casefold() for x in there] == [x.casefold() for x in here]
        verdict = "equal" if same else ("NOT EQUAL, only in capitals" if folded else "NOT EQUAL")
        say(f"  {entry.get('name')}: recorded host {there[0]!r}, user {there[1]!r}; "
            f"this Python reads host {here[0]!r}, user {here[1]!r}; {verdict}")


def procs(home: Path) -> list[dict]:
    try:
        return json.loads((home / "data" / f"{PLANT}.procs").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def end(pid: int) -> None:
    """End one process by its number, as `Stop-Process -Id` does."""
    with contextlib.suppress(OSError):
        os.kill(pid, 9 if sys.platform != "win32" else 15)


def alive_pids(said: str) -> list[int]:
    """The pids a status or a refusal says are still alive."""
    return [int(m) for m in re.findall(r"still alive: .*?\(pid (\d+)\)", said)]


def never_contradicts(what: str, said: str) -> None:
    if "none of the" in said and "still alive:" in said:
        fail(f"{what}: status said none of its processes is alive and listed live ones")


# ----------------------------------------------------------------- the path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--previous", default="",
                        help="the release to start from (default: the newest on PyPI)")
    parser.add_argument("--speed", default="60")
    args = parser.parse_args()
    wheel = args.wheel.resolve()

    say(f"python: {sys.version.split()[0]} at {sys.executable}")
    work = Path(tempfile.mkdtemp(prefix="fsmes-older-home-"))
    home = work / "fsmes"
    env = {**os.environ, "FSMES_HOME": str(home), "PYTHONIOENCODING": "utf-8"}
    env.pop("FSMES_PLANT_REGISTRY", None)
    fleet = home / "fleet.toml"

    say("== 1. the release before this one, into this Python ==")
    pip("--upgrade", "pip")
    # The old release is installed with the one library limit it was released
    # without: since 2026-12-04 (opentelemetry-api 1.46.0) every release on
    # PyPI before 0.6.1 answers each request with a 500 when installed fresh,
    # and its plant would never come up. A person who installed it before
    # that day has what this installs. Lift with the limit in pyproject.toml.
    pip(f"factorysemantics-mes=={args.previous}" if args.previous else "factorysemantics-mes",
        "opentelemetry-api<1.46")
    old = version()
    say(f"  installed {old} from PyPI")
    code, _ = run([fsmes(), "demo", PLANT, "--speed", args.speed], env)
    if code != 0:
        fail(f"{old} could not start {PLANT} on this Python, so there is no older home to test")
    until_it_answers()
    recorded_names(home)
    # A person edits the pack - the "differs from the one this installation
    # ships" line he saw - and the plant from the old install stays up for
    # scenario 2.
    plant_toml = home / "packs" / PLANT / "plant.toml"
    plant_toml.write_text(plant_toml.read_text(encoding="utf-8")
                          + "\n# edited by hand on this PC\n", encoding="utf-8")

    say("== 2. what the old release's own write does with each obstacle ==")
    found: dict[str, str] = {}
    found["the old plant still running"] = the_old_write(home, env)
    run([fsmes(), "demo", PLANT, "stop"], env, timeout=600)
    found["nothing in the way"] = the_old_write(home, env)
    attrib("+r", fleet)
    found["fleet file read-only"] = the_old_write(home, env)
    attrib("-r", fleet)
    if sys.platform == "win32":
        attrib("+h", fleet)
        found["fleet file hidden"] = the_old_write(home, env)
        attrib("-h", fleet)
    with held_open(fleet) as held:
        if held:
            found["fleet file held open by another program"] = the_old_write(home, env)
    code, said = run([fsmes(), "doctor", "--out", str(work / "doctor-before.md")], env,
                     timeout=300)
    found["fsmes doctor --out"] = ("wrote it" if code == 0 else
                                   next((ln for ln in said.splitlines() if "appear in" in ln),
                                        f"exit {code}"))
    for obstacle, outcome in found.items():
        say(f"  {old}, {obstacle}: {outcome}")

    say("== 3. the upgrade, with the old install's plant running: the wheel over it ==")
    code, _ = run([fsmes(), "demo", PLANT, "--speed", args.speed], env)
    if code != 0:
        fail(f"{old} could not start {PLANT} a second time")
    until_it_answers()
    upgrade = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--upgrade",
                              str(wheel)], capture_output=True, **AS_WORDS)
    if upgrade.returncode != 0:
        # A release whose plant runs as `Scripts\fsmes.exe` holds that file
        # open, and Windows will not let pip replace a running program: the
        # upgrade has to wait for the old plant to stop. Said, then done the
        # way a person would - stop it with the old install, upgrade again.
        why = next((ln for ln in (upgrade.stdout + upgrade.stderr).splitlines()
                    if "WinError" in ln or "being used" in ln), "pip failed")
        say(f"  the upgrade over {old}'s running plant was refused: {why}")
        code, _ = run([fsmes(), "demo", PLANT, "stop"], env, timeout=600)
        if code != 0:
            fail(f"{old}'s own stop exited {code} before the upgrade")
        pip("--upgrade", "--force-reinstall", "--no-deps", str(wheel))
        pip("--upgrade", str(wheel))
        start_again, _ = run([fsmes(), "demo", PLANT, "--speed", args.speed], env)
        if start_again != 0:
            fail(f"the new install could not start {PLANT} on {old}'s home")
        until_it_answers()
    new = version()
    say(f"  installed {new} from {wheel.name}")
    results: list[str] = []

    def demo(obstacle: str, *, may_refuse: bool) -> None:
        say(f"-- {obstacle}: fsmes demo {PLANT}")
        code, said = run([fsmes(), "demo", PLANT, "--speed", args.speed], env)
        for never in NEVER:
            if never in said:
                fail(f"{obstacle}: `fsmes demo {PLANT}` printed {never!r}, which is the "
                     "thing a person must never be left with")
        if code == 0:
            until_it_answers()
            results.append(f"{obstacle}: up")
            stop, _ = run([fsmes(), "demo", PLANT, "stop"], env, timeout=600)
            if stop != 0:
                fail(f"{obstacle}: the stop after it exited {stop}")
            return
        if PLAIN in said:
            if not may_refuse:
                fail(f"{obstacle}: refused a write it had no reason to make")
            results.append(f"{obstacle}: stopped with the plain message")
            return
        if may_refuse and "running" in said:
            results.append(f"{obstacle}: said the plant is running, exit {code}")
            return
        fail(f"{obstacle}: exited {code} with neither a started plant nor the plain message")

    # The first start of the new install meets the old install's plant still
    # up: it is the same plant in the same home, so "up" is the right answer,
    # and the stop after it is the new install stopping the old one's plant.
    demo("the old install's plant still running", may_refuse=True)
    demo("nothing in the way", may_refuse=False)
    attrib("+r", fleet)
    demo("fleet file read-only, nothing to change in it", may_refuse=False)
    attrib("-r", fleet)
    if sys.platform == "win32":
        attrib("+h", fleet)
        demo("fleet file hidden", may_refuse=False)
        attrib("-h", fleet)
    with held_open(fleet) as held:
        if held:
            demo("fleet file held open by another program", may_refuse=True)

    def stale(file: Path) -> None:
        """A fleet file that is not what this start would write, so it must be."""
        with file.open("a", encoding="utf-8") as tail:
            tail.write("\n# a line an older start left\n")

    if sys.platform == "win32":
        # What the PC on 2026-12-02 had: `attrib` said "A H", hidden and not
        # read-only - and here the file has to change, so the write is made.
        stale(fleet)
        attrib("+h", fleet)
        demo("fleet file hidden, and it has to change", may_refuse=False)
        attrib("-h", fleet)
    stale(fleet)
    attrib("+r", fleet)
    demo("fleet file read-only, and it has to change", may_refuse=True)
    attrib("-r", fleet)

    say("== 4. status and stop, in each state that PC was in ==")

    def status(what: str) -> str:
        say(f"-- {what}: fsmes demo {PLANT} status")
        _code, said = run([fsmes(), "demo", PLANT, "status"], env, timeout=300)
        for never in NEVER:
            if never in said:
                fail(f"{what}: status printed {never!r}")
        never_contradicts(what, said)
        return said

    def start() -> None:
        code, _ = run([fsmes(), "demo", PLANT, "--speed", args.speed], env)
        if code != 0:
            fail(f"`fsmes demo {PLANT}` exited {code} on a home it should start")
        until_it_answers()

    def stop(what: str, *, expect: int = 0) -> str:
        say(f"-- {what}: fsmes demo {PLANT} stop")
        code, said = run([fsmes(), "demo", PLANT, "stop"], env, timeout=600)
        if code != expect:
            fail(f"{what}: stop exited {code}, expected {expect}")
        return said

    start()
    if "is up" not in status("up"):
        fail("status did not say the plant is up")

    # Half of it dead: the dashboard ended by its number, the rest left up,
    # the way his PC had a reader and a dashboard where five had been.
    api = next((row["pid"] for row in procs(home) if "dashboard" in row["role"]), None)
    if api is None:
        fail("the roles file names no dashboard process")
    end(api)
    time.sleep(5)
    said = status("the dashboard ended, the rest still running")
    if "still alive:" not in said or f"fsmes demo {PLANT} stop" not in said:
        fail("a half-dead plant's status did not list what is alive and the stop")
    stop("the dashboard ended, the rest still running")
    left = [row["pid"] for row in procs(home)]
    if left:
        fail(f"the stop left a roles file naming {left}")
    status("after that stop")

    # A pid file whose numbers belong to other programs now: written an hour
    # ago, naming a process that started since. It is not the plant's.
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    try:
        data = home / "data"
        (data / f"{PLANT}.pids").write_text(str(other.pid), encoding="utf-8")
        (data / f"{PLANT}.procs").write_text(json.dumps(
            [{"pid": other.pid, "role": "the dashboard and the API", "log": "api.jsonl"}]),
            encoding="utf-8")
        an_hour_ago = time.time() - 3600
        for f in (data / f"{PLANT}.pids", data / f"{PLANT}.procs"):
            os.utime(f, (an_hour_ago, an_hour_ago))
        said = status("a pid file naming a number another program holds now")
        if sys.platform == "win32" and "still alive" in said:
            fail("status called another program's process the plant's")
        if sys.platform == "win32":
            stop("a pid file naming a number another program holds now")
            if other.poll() is not None:
                fail("the stop ended a program the plant never started")
        for f in (data / f"{PLANT}.pids", data / f"{PLANT}.procs"):
            f.unlink(missing_ok=True)
    finally:
        other.kill()

    record = home / "data" / "ownership.toml"

    def recorded_as(kept: str, host: str | None, user: str | None) -> None:
        said = kept
        if host is not None:
            said = re.sub(r'created_on_host = "[^"]*"', f'created_on_host = "{host}"', said)
        if user is not None:
            said = re.sub(r'created_by_user = "[^"]*"', f'created_by_user = "{user}"', said)
        record.write_text(said, encoding="utf-8")

    # Made by another account on this PC, with its processes up: the record
    # names another user, status and a refused stop list what is alive and
    # the command that ends it, and those processes end by it.
    start()
    kept = record.read_text(encoding="utf-8")
    recorded_as(kept, None, "somebody-else")
    try:
        said = status("made by another account, still running")
        if "made by another account on this PC" not in said:
            fail("status of a plant another account made did not say so")
        said = stop("made by another account, still running", expect=1)
        pids = alive_pids(said)
        hand = "Stop-Process -Id" if sys.platform == "win32" else "kill "
        if not pids or hand not in said:
            fail("a refused stop did not name the processes still alive and how to end them")
        for pid in pids:
            end(pid)
        time.sleep(5)
        said = status("those processes ended by hand")
        if "still alive:" in said:
            fail("processes ended by the command the refusal named are still alive")
    finally:
        record.write_text(kept, encoding="utf-8")
    stop("the record put back, nothing running")

    # The PC on 2026-12-02: a folder made on another PC by another user and
    # copied over. Start, status and stop each say so and name the way on;
    # the way on - a new folder - starts the plant; the old folder is left
    # byte for byte as it was.
    recorded_as(kept, "another-pc", "somebody-else")
    copied = record.read_bytes()
    try:
        for what, cmd in (("start", [fsmes(), "demo", PLANT, "--speed", args.speed]),
                          ("status", [fsmes(), "demo", PLANT, "status"]),
                          ("stop", [fsmes(), "demo", PLANT, "stop"])):
            say(f"-- a folder from another PC: fsmes demo {PLANT} {what}")
            code, said = run(cmd, env, timeout=600)
            never_contradicts(f"a folder from another PC, {what}", said)
            if what != "status" and code == 0:
                fail(f"{what} on a folder from another PC exited 0")
            if "it came from another PC" not in said or "FSMES_HOME" not in said:
                fail(f"{what} on a folder from another PC did not say so, or the way on")
        if record.read_bytes() != copied:
            fail("the folder from another PC was changed")
        fresh = work / "fsmes-new"
        anew = {**env, "FSMES_HOME": str(fresh)}
        say(f"-- the way on: FSMES_HOME={fresh.name} fsmes demo {PLANT}")
        code, _ = run([fsmes(), "demo", PLANT, "--speed", args.speed], anew)
        if code != 0:
            fail(f"the fresh start in a new folder exited {code}")
        until_it_answers()
        code, _ = run([fsmes(), "demo", PLANT, "stop"], anew, timeout=600)
        if code != 0:
            fail(f"the stop in the new folder exited {code}")
    finally:
        record.write_text(kept, encoding="utf-8")
    results.append("status and stop: up, half dead, another program's pid, another account, "
                   "a folder from another PC - all said and done as they should be")

    say("== 5. fsmes doctor --out doctor.md, from this Python's own Scripts folder ==")
    out = work / "doctor.md"
    code, _ = run([fsmes(), "doctor", "--out", str(out)], env, timeout=300)
    if code != 0 or not out.is_file():
        fail(f"`fsmes doctor --out` exited {code} and wrote {'a' if out.is_file() else 'no'} file")
    text = out.read_text(encoding="utf-8")
    folder = Path(sys.base_prefix).name
    if folder and folder in text:
        fail(f"the doctor's file names this Python's folder {folder!r}")
    if "leak check: " not in text:
        fail("the doctor's file carries no leak-check line")
    line = next(ln for ln in text.splitlines() if "leak check: " in ln)
    say(f"  written, {len(text.splitlines())} lines; {line.strip()}")
    interp = next((ln for ln in text.splitlines() if "nterpreter" in ln), "")
    say(f"  {interp.strip()}")

    say("== what was found ==")
    for obstacle, outcome in found.items():
        say(f"  {old}'s write, {obstacle}: {outcome}")
    for result in results:
        say(f"  {new}, {result}")


if __name__ == "__main__":
    main()
