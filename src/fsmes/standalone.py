"""A plant from the package: the bottling plant from a pip install, no checkout.

On 2026-10-12 the honest answer to *how much of this could be spun up on a
customer's site?* was **none of it from pip**. The 0.2.0 wheel carried no file
under `labs/`; `fsmes plant` wanted a repository root and
`labs/multiplant/fleet.toml`; `docs/operate/deploy.md` opened with `git clone`.
Everything the lab demonstrates - the eight-hour shift, the four-link chain,
the cold lot's defects, the stop you can click - lived only in a checkout.

This module closes that, and it closes it without inventing a second way to
run a plant. The wheel now carries the two lab packs as package data
(`fsmes/data/packs/{bottling,machining}`, see `pyproject.toml`), and what
follows is the small amount of *arranging* an install with no checkout needs:

1. a **home** - one per-user directory, because site-packages is read-only and
   must stay that way (`~/.local/share/fsmes`, `%LOCALAPPDATA%\\fsmes`,
   `~/Library/Application Support/fsmes`, or `FSMES_HOME`);
2. a **writable copy of the pack** under it, because a pack's `replay_dir` is
   a path inside the pack and the replay is generated, not shipped;
3. a **fleet file** under it listing those copies, with its `[environment]
   data_dir` pointing at the home - which is the one thing
   `FSMES_PLANT_REGISTRY` has always meant, so nothing downstream changes;
4. the **replay**, generated once from `line.json` on first start.

Then it runs `fsmes fleet create`, `fsmes fleet start` and `fsmes fleet stop` -
the commands a checkout runs, unchanged, as child processes, so each gets its
own Settings built from the environment the plant actually has. Nothing here
is a second code path for starting a plant: if this file were deleted, the
checkout path would be exactly as it is.

What it deliberately does **not** do: write anything under site-packages,
ship the replay (9.7 MB for bottling, and deterministic from a seed in
`line.json`), or let a shipped pack become a second source of truth - the
copies in the wheel are diffed against `labs/multiplant/<name>` by the
`wheel-plant` CI job and by `tests/test_the_wheel_ships_the_lab_packs.py`.
"""

from __future__ import annotations

import contextlib
import errno
import filecmp
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from importlib import resources
from pathlib import Path

from fsmes import firstrun
from fsmes import plant as plants

#: Where the wheel keeps its copies of the lab packs, under `fsmes/data/`.
PACKS_IN_PACKAGE = ("data", "packs")

#: The one variable that moves everything a packaged plant writes. Set it and
#: the home below, the pack copies, the databases, the logs and the generated
#: replay all move together; leave it and each platform's own per-user data
#: directory is used.
HOME_ENV = "FSMES_HOME"

#: What the fleet file this module writes says about itself. A person who finds
#: it has to be able to tell that a command wrote it and which one.
FLEET_HEADER = """\
# The fleet of a FactorySemantics MES installed from a package.
#
# Written by `fsmes demo <plant>`, and rewritten by it on every start from the
# pack directories beside this file. It is a normal fleet file: `fsmes plant`,
# `fsmes fleet` and the systemd units all read it when FSMES_PLANT_REGISTRY
# points here, which is what `fsmes demo <plant>` sets for its children.
#
# The packs are copies of the ones the package ships, because a pack names its
# generated line data by a path inside itself and nothing may be written under
# site-packages. Edit them freely - ports, host, time zone - and
# `fsmes demo <plant>` will say that yours differ and keep yours. `--refresh`
# replaces them with the package's.
"""


# --------------------------------------------------------------------- the home


def home() -> Path:
    """The per-user directory a packaged plant lives in.

    One place, chosen by the platform's own convention rather than by a
    dot-directory in `$HOME` on every system, and overridable by `FSMES_HOME`
    for the two cases that need it: a CI job that must leave nothing behind,
    and a plant PC whose user profile is on a network share.
    """
    override = os.environ.get(HOME_ENV)
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "fsmes"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "fsmes"
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "fsmes"


def packs_dir(where: Path) -> Path:
    return where / "packs"


def data_dir(where: Path) -> Path:
    return where / "data"


def fleet_file(where: Path) -> Path:
    return where / "fleet.toml"


# ------------------------------------------------------------- what is shipped


def shipped() -> list[str]:
    """The packs this installation carries, by directory name, sorted.

    Read from the package rather than from a list in code, so a pack added to
    `pyproject.toml`'s force-include appears here with no second edit. An
    install that carries none - which is every release up to and including
    0.2.0 - gets an empty list and a command that says so.
    """
    try:
        root = resources.files("fsmes").joinpath(*PACKS_IN_PACKAGE)
        return sorted(entry.name for entry in root.iterdir()
                      if entry.joinpath("plant.toml").is_file())
    except (OSError, FileNotFoundError, NotADirectoryError, ModuleNotFoundError):
        return []


def _copy(source: Path, target: Path) -> None:
    """The pack, as a directory, with nothing of the old copy left behind."""
    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)


def _same(source: Path, target: Path) -> bool:
    """Do these two pack directories hold the same files, byte for byte?

    `out/` is left out of the comparison on purpose: it is generated, it is
    never shipped, and a plant that has run has one while the package never
    does. Everything else being equal is what "this copy is the package's" means.
    """
    def listing(where: Path) -> set[str]:
        return {p.relative_to(where).as_posix() for p in where.rglob("*")
                if p.is_file() and not p.relative_to(where).as_posix().startswith("out/")}

    names = listing(source)
    if names != listing(target):
        return False
    return all(filecmp.cmp(source / n, target / n, shallow=False) for n in names)


def install_pack(name: str, where: Path, *, refresh: bool = False, echo=print) -> Path:
    """A writable copy of a shipped pack under the home, and say what happened.

    Absent: copied. Already there and identical: nothing said. Already there
    and different - the person edited it, or the package was upgraded under
    it - **theirs is kept** and the difference is stated. A command that
    silently reverted the port somebody had changed would be worse than one
    that is one line longer.
    """
    available = shipped()
    if name not in available:
        total = f"{len(available)} pack(s)" if available else "no packs"
        known = f": {', '.join(available)}" if available else (
            " - this release ships none, and `fsmes demo <plant>` needs one")
        raise LookupError(f"This installation carries {total}{known}. There is no {name!r}.")

    target = packs_dir(where) / name
    with resources.as_file(
            resources.files("fsmes").joinpath(*PACKS_IN_PACKAGE, name)) as source:
        if not (target / "plant.toml").is_file():
            _copy(Path(source), target)
            echo(f"  pack: copied {name} out of the package into {target}")
        elif refresh:
            _copy(Path(source), target)
            echo(f"  pack: replaced {target} with the one this installation ships")
        elif not _same(Path(source), target):
            echo(f"  pack: {target} differs from the one this installation ships "
                 f"(edited here, or the package was upgraded under it) - keeping yours; "
                 f"`--refresh` replaces it")
        else:
            echo(f"  pack: {target}")
    return target


def write_fleet(where: Path) -> Path:
    """The fleet file, listing every pack copy under the home.

    Rewritten on every start from what is on disk rather than appended to, so
    a pack directory somebody deleted stops being listed and a second plant
    installed later needs no second edit. Paths stay relative to the fleet
    file - that is what makes a fleet file and its packs movable together -
    and `data_dir` is absolute, because it is a statement about this machine.

    **Written only when it would change** (2026-12-02). Until then every start
    rewrote it, so a home whose file Windows would not let us rewrite - one
    marked read-only, or held open by another program - could not start a
    plant even when the file already said exactly the right thing. And an
    existing file is opened as it stands and cut to length rather than
    recreated, because Windows refuses to recreate a file marked hidden
    (`CreateFile` with `CREATE_ALWAYS` is "access denied" on one) and is
    happy to write into it.
    """
    packs = packs_dir(where)
    packs.mkdir(parents=True, exist_ok=True)
    listed = sorted(p.name for p in packs.iterdir() if (p / "plant.toml").is_file())
    file = fleet_file(where)
    file.parent.mkdir(parents=True, exist_ok=True)
    text = (FLEET_HEADER
            + "\npacks = [" + ", ".join(f'"packs/{n}"' for n in listed) + "]\n"
            + "\n[environment]\n"
            + f'data_dir = "{data_dir(where).as_posix()}"\n')
    if file.is_file():
        with contextlib.suppress(OSError, UnicodeDecodeError):
            if file.read_text(encoding="utf-8") == text:
                return file
        with file.open("r+", encoding="utf-8") as existing:
            existing.write(text)
            existing.truncate()
    else:
        file.write_text(text, encoding="utf-8")
    return file


class CannotWrite(RuntimeError):
    """This home refused a write the demo's start needs; the message says why."""


#: The errors that mean "not allowed to write here", as opposed to "full disk"
#: or "no such drive". `PermissionError` is EACCES and EPERM; a read-only
#: file system is its own errno.
_REFUSED = (errno.EACCES, errno.EPERM, errno.EROFS)


def refused_write(exc: OSError, name: str, where: Path) -> str:
    """What a person reads when the home would not take a write, in words.

    Never the bare errno: on 2026-12-02 "[Errno 13] Permission denied" on the
    fleet file was the whole of what a person on a Windows PC was told, and it
    names neither a cause nor a next step. This names the file, the reasons
    that are likely, and the two ways out, the first of which is the one this
    product itself causes: a plant started from this home earlier, perhaps by
    an older install, still running.
    """
    file = exc.filename or where
    system = "Windows" if sys.platform == "win32" else "This system"
    move = ('$env:FSMES_HOME = "$HOME\\fsmes-demo"' if sys.platform == "win32"
            else 'export FSMES_HOME="$HOME/fsmes-demo"')
    return "\n".join([
        f"  not starting {name}: {system} would not let this installation write {file}.",
        "  The likely reasons:",
        f"    - a plant from this folder is still running, perhaps one an older install "
        f"started: stop it with `fsmes demo {name} stop`, then run `fsmes demo {name}` again;",
        "    - the file or its folder is marked read-only, or another program has it open "
        "(an editor, a sync or backup tool, an antivirus scan): close it, or clear the "
        "read-only mark in the file's Properties;",
        "    - the folder belongs to another user account, or to an administrator's "
        "earlier run.",
        f"  Or leave this folder alone and use another one: set {HOME_ENV} to an empty "
        f"folder you own ({move}) and run `fsmes demo {name}` again.",
    ])


@contextlib.contextmanager
def _writing_into(name: str, where: Path):
    """Turn a refused write anywhere inside into one `CannotWrite`, said plainly."""
    try:
        yield
    except OSError as exc:
        if exc.errno in _REFUSED or isinstance(exc, PermissionError):
            raise CannotWrite(refused_write(exc, name, where)) from exc
        raise


# ------------------------------------------------------------------ the replay


def line_description(pack: Path) -> Path | None:
    """`line.json` in the pack, which is what the replay is generated from."""
    candidate = pack / "line.json"
    return candidate if candidate.is_file() else None


def replay_dir(pack: Path) -> Path:
    """Where this pack's generated line data goes.

    Read out of the pack rather than assumed to be `out`, because a pack says
    so in `[files] replay_dir` and the one place that decides is the pack.
    """
    from fsmes.pack import format as fmt

    read = fmt.read(pack)
    stated = read.table("files").get("replay_dir")
    return read.path(str(stated)) if stated else pack / "out"


def has_replay(pack: Path) -> bool:
    out = replay_dir(pack)
    return out.is_dir() and any(out.glob("*.csv"))


def _through(cmd: list[str], *, cwd: Path | None = None, env: dict | None = None,
             echo=print, indent: str = "    ") -> tuple[int, str]:
    """Run one `fsmes` command, passing its words through as they are written.

    Line by line rather than `capture_output=True`, because first start spends
    a couple of minutes generating a shift and a command that says nothing for
    two minutes is a command a person kills. Returns the exit code and
    everything it said, for the caller that needs to quote it in an error.

    Read as UTF-8, which is what the command on the other end writes: `text=True`
    alone decodes in the console's code page, and on Windows that is cp1252, so
    `instance 471ffac1... written to ...` reached the log on 2026-10-12 as the
    three cp1252 characters that one UTF-8 ellipsis spells. These are the inner
    command's own words on their way to a person; pass them through unchanged.
    """
    said: list[str] = []
    with subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, bufsize=1,
                          encoding="utf-8", errors="replace") as child:
        assert child.stdout is not None
        for line in child.stdout:
            said.append(line.rstrip())
            if line.strip():
                echo(f"{indent}{line.rstrip()}")
    return child.returncode, "\n".join(said)


def generate_replay(pack: Path, *, echo=print) -> float | None:
    """Generate this pack's line data, and return how long it took.

    `None` when there was nothing to generate: a pack with no `line.json` is
    not broken, it is a pack whose plant does not simulate, and one that
    already has its CSVs is one that has been started before.

    Generated rather than shipped because it is large (six stations x 28,800
    rows is 9.7 MB for bottling, against a 2 MB wheel) and because the
    generator is deterministic - `line.json` carries the seed, so the same
    description gives byte-identical output on every machine that runs it.
    A shipped CSV would be a second copy of a thing a seed already states.
    """
    description = line_description(pack)
    if description is None or has_replay(pack):
        return None
    out = replay_dir(pack)
    echo(f"  replay: generating {out} from {description.name} (once; it is not shipped)")
    started = time.monotonic()
    code, said = _through([*plants.fsmes_command(), "sim-generate", str(description),
                           "--out", str(out)], echo=echo, indent="      ")
    took = time.monotonic() - started
    if code != 0:
        raise RuntimeError(
            f"`fsmes sim-generate {description}` exited {code}:\n{said.strip()}")
    echo(f"  replay: {out} written in {took:.0f} s")
    return took


# ------------------------------------------------------------------- the plant


def prepare(name: str, *, where: Path | None = None, refresh: bool = False,
            echo=print) -> tuple[Path, Path]:
    """Everything a packaged plant needs before a process starts: the home, the
    pack copy, the fleet file, the replay. Returns the home and the pack."""
    where = (where or home()).expanduser()
    with _writing_into(name, where):
        where.mkdir(parents=True, exist_ok=True)
        data_dir(where).mkdir(parents=True, exist_ok=True)
        echo(f"  home: {where}")
        pack = install_pack(name, where, refresh=refresh, echo=echo)
        file = write_fleet(where)
    echo(f"  fleet: {file}")
    # Set before anything reads it: `fsmes.plant.environment()` caches the
    # table it finds, and every child process below inherits this.
    os.environ[plants.REGISTRY_ENV] = str(file)
    plants.environment.cache_clear()
    generate_replay(pack, echo=echo)
    return where, pack


def _fsmes(where: Path, *args: str, echo=print) -> int:
    """One `fsmes` command against this home, with its output passed through.

    A child process rather than a call into the same interpreter, for the
    reason `fsmes plant <name> init` already spawns children: a plant's
    settings live in its environment, `Settings` is built once per process and
    cached, and a command that has already built one cannot honestly run
    another plant's.
    """
    code, _ = _through([*plants.fsmes_command(), *args], cwd=where,
                       env={**os.environ, plants.REGISTRY_ENV: str(fleet_file(where))},
                       echo=echo)
    return code


def is_built(name: str, where: Path) -> bool:
    """Has this installation already built this plant in this home?

    Asked of the ownership record, which is the file `fsmes fleet` itself
    reads - not of the database file, which exists the moment anything touches
    it and says nothing about whether the pack was ever applied.
    """
    from fsmes.fleet import owned

    return owned.load(data_dir(where)).entry(name) is not None


def bring_up_to_date(name: str, where: Path, *, echo=print) -> int:
    """Bring a plant this home already built to the schema this version runs.

    Until 2026-11-12 `fsmes demo <plant>` started whatever database it found.
    A bottling plant made on 0.3.0 or 0.4.2, started under 0.5.0, then
    answered every request 500 (`no such column: equipment.retired_at`): the
    upgrade a person does with `pip install --upgrade` left them a plant with
    a dead screen and a four-line workaround on a release page.

    So before any process starts, the database is read against the head the
    package ships, and:

    - at head: nothing is said and nothing is done;
    - behind (or made before the migrations shipped): a SQLite file is copied
      first, through SQLite's own backup as `fsmes backup` copies it, then
      `fsmes init-db --plant <name>` runs, and one line says where the copy is
      and which schema went to which. A server database is not copied here -
      PostgreSQL has `pg_dump` - and the line says so;
    - ahead (a newer package wrote it): refused, with the version to install;
    - a migration that fails, or a database that does not answer: refused,
      and the plant does not start. Unknown is not "fine".

    A plant that is already answering is not migrated underneath its own
    processes; the line says how to stop it and start it again.

    Returns 0 when the plant may start, non-zero when it may not.
    """
    from fsmes import __version__, schema, storage
    from fsmes import backup as backups
    from fsmes.pack import fleet as packs

    cfg = packs.load(where)[name]
    url = plants.database_url(name, cfg, where)
    reading = storage.look(url, f"{name}'s database")
    if not reading.answered:
        echo(f"  not starting {name}: {reading.sentence()}")
        return 1
    if reading.head is None:
        echo(f"  not starting {name}: this package cannot read its own migrations, so "
             "nothing can say whether its database is at the current schema. Reinstall it: "
             "py -m pip install --force-reinstall factorysemantics-mes")
        return 1
    if reading.at_head:
        return 0
    if reading.revision is not None and not schema.knows(reading.revision):
        echo(f"  not starting {name}: its database is at schema {reading.revision}, which "
             f"version {__version__} of FactorySemantics MES does not know - a newer version "
             "made it. Install that newer version again (py -m pip install --upgrade "
             "factorysemantics-mes) and start it with that; this version would read the "
             "database wrongly.")
        return 1
    if plants.answers(str(cfg.get("api_host") or "127.0.0.1"), int(cfg["api_port"])):
        echo(f"  {name} is running on a database behind this version, and is not migrated "
             f"underneath its own processes. `fsmes demo {name} stop`, then `fsmes demo "
             f"{name}`: the start brings it up to date and says so.")
        return 0

    was = reading.revision or ("empty" if reading.empty else "unstamped")
    # What is printed comes from the pack, never from `url`: that one carries
    # the password `database_password_file` put back.
    named = cfg.get("database_url")
    db = None if named else data_dir(where) / f"{name}.db"
    copy: Path | None = None
    if db is not None:
        copy = db.with_name(f"{db.name}.pre-migrate-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
        backups._copy_sqlite(db, copy)
    code, said = _through([*plants.fsmes_command(), "init-db", "--plant", name], cwd=where,
                          env={**os.environ, plants.REGISTRY_ENV: str(fleet_file(where))},
                          echo=lambda _line: None)
    after = storage.look(url, f"{name}'s database")
    if code != 0 or not after.at_head:
        kept = (f"The database before the attempt is kept at {copy}." if copy else
                "Nothing was copied here, because it is on a database server: restore it "
                "from that server's own backup if it needs one.")
        echo(f"  not starting {name}: its database could not be brought from schema {was} "
             f"to {reading.head}. {kept} What `fsmes init-db` said:")
        for line in said.splitlines():
            if line.strip():
                echo(f"      {line.rstrip()}")
        return code or 1
    if copy is not None:
        echo(f"  {name}: database backed up to {copy}, schema {was} -> {after.revision}")
    else:
        echo(f"  {name}: database on {storage.redacted(str(named))} not copied here (a server "
             f"database's backup is its own, pg_dump), schema {was} -> {after.revision}")
    return 0


def start(name: str, *, where: Path | None = None, speed: float | None = None,
          refresh: bool = False, echo=print) -> int:
    """Bring a packaged plant up, building it first if this home has not got it."""
    where, pack = prepare(name, where=where, refresh=refresh, echo=echo)
    return build_and_start(name, where, pack, speed=speed, echo=echo)


def build_and_start(name: str, where: Path, pack: Path, *, speed: float | None = None,
                    echo=print) -> int:
    """Build this plant if this home has not got it, then start it.

    Shared by the shipped packs and by a pack built here from a shape file:
    once a pack is under the home with a fleet file beside it, the two paths
    are the same `fsmes fleet` commands a checkout runs.
    """
    with _writing_into(name, where):
        return _build_and_start(name, where, pack, speed=speed, echo=echo)


def _build_and_start(name: str, where: Path, pack: Path, *, speed: float | None,
                     echo) -> int:
    # Look before launching five processes. A port somebody else holds does
    # not stop a start; it kills the process that wanted it a second later,
    # in a log file nobody is reading yet.
    if blocked := firstrun.in_the_way(name, pack, data_dir=data_dir(where),
                                      logs=logs_dir(name, where)):
        for line in blocked:
            echo(line)
        return 1
    if not is_built(name, where):
        echo(f"  building {name} from {pack} (once)")
        if (code := _fsmes(where, "fleet", "create", str(pack), "--root", str(where),
                           echo=echo)):
            return code
    elif (code := bring_up_to_date(name, where, echo=echo)):
        return code
    args = ["fleet", "start", name, "--root", str(where)]
    if speed is not None:
        args += ["--speed", str(speed)]
    return _fsmes(where, *args, echo=echo)


def place_pack(name: str, source: Path, where: Path, *, echo=print) -> Path:
    """Put a pack built on this machine under the home, beside the shipped ones.

    The shape-built path needs this because its pack comes from a shape file in
    somebody's downloads folder, not from inside the package. Everything after
    it - the fleet file, the replay, `fsmes fleet create` - is identical.

    A pack already there and identical is left alone, because its generated
    replay is beside it and regenerating a shift nothing changed is a minute of
    somebody's evening. A pack already there and different is replaced, and the
    replacement is said out loud: the shape is the source of truth, and a
    person who changed the buffer and ran the command again meant it.
    """
    target = packs_dir(where) / name
    if (target / "plant.toml").is_file():
        if _same(source, target):
            echo(f"  pack: {target} (the same pack as last time; its replay is kept)")
            return target
        echo(f"  pack: replacing {target} - this shape makes a different pack than the "
             f"one there, so its generated replay goes with it and is made again")
    _copy(source, target)
    echo(f"  pack: {target}")
    return target


def prepare_built(name: str, source: Path, *, where: Path | None = None,
                  echo=print) -> tuple[Path, Path]:
    """`prepare`, for a pack built here rather than shipped in the package."""
    where = (where or home()).expanduser()
    with _writing_into(name, where):
        where.mkdir(parents=True, exist_ok=True)
        data_dir(where).mkdir(parents=True, exist_ok=True)
        echo(f"  home: {where}")
        pack = place_pack(name, source, where, echo=echo)
        file = write_fleet(where)
    echo(f"  fleet: {file}")
    os.environ[plants.REGISTRY_ENV] = str(file)
    plants.environment.cache_clear()
    generate_replay(pack, echo=echo)
    return where, pack


def logs_dir(name: str, where: Path) -> Path:
    """Where this plant's processes write, for a line that sends somebody to read one."""
    return where / "logs" / name


def stop(name: str, *, where: Path | None = None, echo=print) -> int:
    """Stop a packaged plant, including one that has stopped answering.

    **Why this passes `--force` and `fsmes fleet stop` still asks for it.**
    The gate's two properties are ownership and liveness. `--force` gives up
    liveness only: a plant this installation did not create is refused with
    the flag exactly as without it, and that is unchanged here. What is
    different on this path is who is typing. `fsmes demo bottling stop` can
    only ever mean the one plant this installation made in this home on this
    machine - there is no `--root`, no other host, nothing to confuse it with
    - so a person typing it about a plant that is not answering is already
    saying they meant it. Asking them for a flag that lives on a different
    command, five words and a `--root` away, is how 2026-10-13 went: the
    first Windows user was left with two pids on his screen and no way out
    that the product had told him about. `fsmes fleet stop` keeps its flag,
    because there a name can mean a plant on another host that somebody else
    is watching.

    What it found and what it did are printed, because a command that
    silently does more than it was asked is worse than one that asks.
    """
    where = (where or home()).expanduser()
    if not fleet_file(where).is_file():
        echo(f"  nothing to stop: no fleet file at {fleet_file(where)}")
        return 1
    os.environ[plants.REGISTRY_ENV] = str(fleet_file(where))
    plants.environment.cache_clear()
    seen = firstrun.look(name, data_dir=data_dir(where), logs=logs_dir(name, where))
    for line in firstrun.what_stop_found(seen):
        echo(line)
    code = _fsmes(where, "fleet", "stop", name, "--root", str(where), "--force", echo=echo)
    if code == 0:
        for line in firstrun.what_stop_leaves(seen):
            echo(line)
    else:
        # Looked at again: the refusal may have come after a part of it
        # stopped, and the numbers said must be the ones still alive now.
        for line in firstrun.what_a_refused_stop_leaves(
                firstrun.look(name, data_dir=data_dir(where), logs=logs_dir(name, where))):
            echo(line)
    return code


def status(name: str, *, where: Path | None = None, echo=print) -> int:
    where = (where or home()).expanduser()
    if not fleet_file(where).is_file():
        echo(f"  no fleet file at {fleet_file(where)} - this home has no plant yet")
        return 1
    os.environ[plants.REGISTRY_ENV] = str(fleet_file(where))
    plants.environment.cache_clear()
    code = _fsmes(where, "fleet", "status", name, "--root", str(where), echo=echo)
    # The fleet has said what state this plant is in. This says what to do
    # about it, which is the half that was missing at 07:50 on 2026-10-13.
    for line in firstrun.what_status_should_say(
            firstrun.look(name, data_dir=data_dir(where), logs=logs_dir(name, where))):
        echo(line)
    return code


# ------------------------------------------------------- what to say afterwards


def how_to_sign_in(name: str, pack: Path) -> list[str]:
    """What a person needs on screen once the plant is up: the address, an
    account, and what is switched off on this machine.

    The accounts are the lab list and are named here as the lab passwords they
    are - `fsmes.plant.LAB_ONLY_*` says the same thing in the same words. A
    plant anybody can reach needs a pack with its own `[[accounts]]`; this is
    an evaluation plant on loopback.
    """
    from fsmes.pack import format as fmt

    serve = fmt.read(pack).table("serve")
    host = serve.get("api_host", "127.0.0.1")
    port = serve.get("api_port")
    lines = [
        f"  {name} is on http://{host}:{port}/dashboard",
        "  sign in as SCOTT / operator (an operator), ADMIN / admin, or "
        "FLOOR-SUP / supervisor",
        "  these are lab passwords in the open; a plant anybody else can reach "
        "names its own accounts in its pack",
    ]
    if not os.environ.get("ANTHROPIC_API_KEY"):
        lines.append("  no ANTHROPIC_API_KEY here, so the AI tab's chat will not answer "
                     "and the floor assistant is off; every other screen is unaffected")
    lines.append(f"  stop it with: fsmes demo {name} stop")
    return lines
