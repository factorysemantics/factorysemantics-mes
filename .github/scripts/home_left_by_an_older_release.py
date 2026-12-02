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
4. `fsmes doctor --out doctor.md` from that Python's own `Scripts` folder:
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
import subprocess
import sys
import tempfile
import time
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
    pip(f"factorysemantics-mes=={args.previous}" if args.previous else "factorysemantics-mes")
    old = version()
    say(f"  installed {old} from PyPI")
    code, _ = run([fsmes(), "demo", PLANT, "--speed", args.speed], env)
    if code != 0:
        fail(f"{old} could not start {PLANT} on this Python, so there is no older home to test")
    until_it_answers()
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
    pip("--upgrade", str(wheel))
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

    say("== 4. fsmes doctor --out doctor.md, from this Python's own Scripts folder ==")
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
