"""`fsmes demo <plant>` on a home it cannot write: started, or told why in words.

On 2026-12-02 a person on a Windows PC upgraded to the pip release, ran
`fsmes demo bottling`, and was told "[Errno 13] Permission denied" on the
fleet file in a home an older install had left - and nothing else. That file
was marked hidden. Windows refuses to *recreate* a hidden file (`CreateFile`
with `CREATE_ALWAYS` is "access denied" on one), which is what a bare
`write_text` asks for, and it was rewritten on every start whether or not
anything in it had changed.

So the fleet file is now written only when it would change, an existing one
is written into rather than recreated, and a write the home really refuses -
read-only, held open by another program, another user's folder - ends in one
message that names the file, the likely reasons and the next step.
"""

from __future__ import annotations

import errno
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fsmes import standalone

#: A user nobody is. Paths in these tests never carry a real person's name.
SOMEONE = "C:/Users/pjq/AppData/Local/fsmes/fleet.toml"

windows_only = pytest.mark.skipif(sys.platform != "win32",
                                  reason="file attributes and share modes are Windows'")
not_as_root = pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                                 reason="root writes into a read-only file anyway")


def a_home(tmp_path: Path) -> Path:
    """A home with one pack copy in it, as `fsmes demo` leaves one."""
    home = tmp_path / "fsmes"
    pack = standalone.packs_dir(home) / "bottling"
    pack.mkdir(parents=True)
    (pack / "plant.toml").write_text('[plant]\nname = "bottling"\n', encoding="utf-8")
    return home


def stale(file: Path) -> None:
    """A fleet file that is not what the next start would write."""
    with file.open("a", encoding="utf-8") as tail:
        tail.write("\n# a line an older start left\n")


def read_only(file: Path) -> None:
    file.chmod(0o444)       # on Windows this is the read-only attribute


def attrib(flag: str, file: Path) -> None:
    subprocess.run(["attrib", flag, str(file)], check=True)


@pytest.fixture(autouse=True)
def _writable_again(monkeypatch, tmp_path):
    """Every fleet file writable again, and the fleet variable `prepare` sets
    put back: left set, it hands the next test this one's home."""
    from fsmes import plant as plants

    monkeypatch.setenv(plants.REGISTRY_ENV, "")
    monkeypatch.delenv(plants.REGISTRY_ENV)
    yield
    plants.environment.cache_clear()
    for file in tmp_path.rglob("fleet.toml"):
        if sys.platform == "win32":
            subprocess.run(["attrib", "-r", "-h", str(file)], check=False)
        file.chmod(0o644)


# ---------------------------------------------------------------- the message


def test_the_message_names_the_file_the_reasons_and_both_ways_out():
    refused = PermissionError(errno.EACCES, "Permission denied", SOMEONE)
    said = standalone.refused_write(refused, "bottling", Path("C:/Users/pjq/AppData/Local/fsmes"))

    assert SOMEONE in said, "which file"
    assert "fsmes demo bottling stop" in said, "the cause this product can make itself"
    assert "read-only" in said and "another program has it open" in said
    assert standalone.HOME_ENV in said, "and the way round it: another folder"
    assert "Errno" not in said and "Permission denied" not in said, (
        "never the bare errno: it names neither a cause nor a next step")


def test_a_write_refused_for_another_reason_than_permission_is_not_called_one(tmp_path):
    full = OSError(errno.ENOSPC, "No space left on device", str(tmp_path / "fleet.toml"))
    with pytest.raises(OSError) as raised, standalone._writing_into("bottling", tmp_path):
        raise full
    assert raised.value is full, "a full disk is not a permission problem, and is not said as one"


# -------------------------------------------------------- what is not written


@not_as_root
def test_a_fleet_file_that_already_says_the_right_thing_is_not_written_again(tmp_path):
    home = a_home(tmp_path)
    file = standalone.write_fleet(home)
    before = file.read_text(encoding="utf-8")
    read_only(file)

    assert standalone.write_fleet(home) == file, (
        "a start that has nothing to change in the file does not need to write it, "
        "so a file this home will not let us write does not stop it")
    assert file.read_text(encoding="utf-8") == before


@not_as_root
def test_a_home_an_older_release_left_starts_with_its_fleet_file_read_only(
        monkeypatch, tmp_path):
    """The home he had: an edited pack, the fleet file every release since
    0.3.0 writes byte for byte the same, and a mark on it the new start must
    not trip over."""
    home = tmp_path / "fsmes"
    monkeypatch.setattr(standalone, "generate_replay", lambda pack, echo=print: None)
    monkeypatch.setattr(standalone, "shipped", lambda: ["bottling"])
    monkeypatch.setattr(standalone, "install_pack",
                        lambda name, where, refresh=False, echo=print:
                        standalone.packs_dir(where) / name)
    a_home(tmp_path)
    read_only(standalone.write_fleet(home))

    said: list[str] = []
    where, pack = standalone.prepare("bottling", where=home, echo=said.append)

    assert where == home and pack.name == "bottling"
    assert any("fleet:" in line for line in said)


# --------------------------------------------------------------- the refusals


@not_as_root
def test_a_read_only_fleet_file_that_must_change_stops_the_start_in_words(tmp_path):
    home = a_home(tmp_path)
    file = standalone.write_fleet(home)
    stale(file)
    read_only(file)

    with pytest.raises(standalone.CannotWrite) as refused, \
            standalone._writing_into("bottling", home):
        standalone.write_fleet(home)

    said = str(refused.value)
    assert str(file) in said
    assert "would not let this installation write" in said
    assert "fsmes demo bottling stop" in said and standalone.HOME_ENV in said
    assert "Errno" not in said


@not_as_root
def test_fsmes_demo_on_a_home_it_cannot_write_prints_the_message_and_no_traceback(
        monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from fsmes import cli

    home = a_home(tmp_path)
    file = standalone.write_fleet(home)
    stale(file)
    read_only(file)
    monkeypatch.setenv(standalone.HOME_ENV, str(home))
    monkeypatch.setattr(standalone, "shipped", lambda: ["bottling"])
    monkeypatch.setattr(standalone, "install_pack",
                        lambda name, where, refresh=False, echo=print:
                        standalone.packs_dir(where) / name)

    result = CliRunner().invoke(cli.app, ["demo", "bottling"])

    assert result.exit_code == 1, result.output
    assert "would not let this installation write" in result.output
    assert "Errno" not in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit), (
        "a refused write is a sentence, never a traceback")


# ------------------------------------------------------------------- Windows


@windows_only
def test_a_hidden_fleet_file_is_written_into_and_the_start_goes_on(tmp_path):
    """The attributes his file had: `A H`, hidden and not read-only."""
    home = a_home(tmp_path)
    file = standalone.write_fleet(home)
    stale(file)
    attrib("+h", file)

    assert standalone.write_fleet(home) == file
    assert "an older start left" not in file.read_text(encoding="utf-8"), (
        "the hidden file was rewritten, which a bare write_text cannot do on Windows")


@windows_only
def test_a_fleet_file_another_program_holds_open_is_said_in_words(tmp_path):
    import ctypes

    home = a_home(tmp_path)
    file = standalone.write_fleet(home)
    stale(file)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    # GENERIC_READ, share nothing, OPEN_EXISTING: an editor that locks, a sync
    # client, an antivirus scan.
    handle = kernel.CreateFileW(str(file), 0x80000000, 0, None, 3, 0, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    try:
        with pytest.raises(standalone.CannotWrite) as refused, \
                standalone._writing_into("bottling", home):
            standalone.write_fleet(home)
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))
    assert "Windows would not let this installation write" in str(refused.value)
