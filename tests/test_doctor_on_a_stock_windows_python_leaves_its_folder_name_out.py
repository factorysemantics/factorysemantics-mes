"""`fsmes doctor` on a stock Windows Python: the file is written, its folder is not in it.

On 2026-12-02 `fsmes doctor --out doctor.md` on a Windows PC with a python.org
Python 3.14 refused to write its report: "1 value(s) this installation read
appear in the file: 'Python314'". The check was right. The scrub was what let
it through, twice over:

* the installer puts Python under the user's home
  (`~/AppData/Local/Programs/Python/Python314`), and `shape_path` took the
  first anchor that matched - the home - rather than the deepest, so the
  interpreter came out as `~/.../Python314/python.exe` instead of
  `<python>/python.exe`;
* and the rule that carries an interpreter's name whole (`python3.14`,
  `python.exe`) carried *any* part of the path that looked like one, so the
  folder `Python314` went through as it stood.

The check is not touched. These build that layout under a made-up home, on
any platform, and ask the scrub and the whole command.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from fsmes import standalone
from fsmes.doctor import scrub


@pytest.fixture
def a_stock_install(monkeypatch, tmp_path):
    """A user's home with Python where the python.org installer puts it."""
    home = tmp_path / "Users" / "pjq"
    python = home / "AppData" / "Local" / "Programs" / "Python" / "Python314"
    (python / "Scripts").mkdir(parents=True)
    (python / "python.exe").write_text("", encoding="utf-8")
    (python / "Scripts" / "fsmes.exe").write_text("", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(sys, "prefix", str(python))
    monkeypatch.setattr(sys, "base_prefix", str(python))
    monkeypatch.setattr(sys, "executable", str(python / "python.exe"))
    return home, python


def test_the_interpreter_under_the_home_is_named_by_what_it_is(a_stock_install):
    _home, python = a_stock_install

    assert scrub.shape_path(python / "python.exe") == "<python>/python.exe"
    assert scrub.shape_path(python / "Scripts" / "fsmes.exe") == "<python>/Scripts/fsmes.exe"


def test_a_folder_named_like_an_interpreter_is_shaped_like_any_other_folder(a_stock_install):
    home, _python = a_stock_install
    elsewhere = home / "tools" / "Python314" / "python3.14"

    said = scrub.shape_path(elsewhere)

    assert "Python314" not in said, "as a folder it is a name somebody's installer chose"
    assert said.endswith("/python3.14"), "as the file at the end it is which Python this is"


def test_doctor_writes_its_file_from_a_stock_windows_python(monkeypatch, tmp_path,
                                                            a_stock_install):
    from fsmes import doctor
    from fsmes import plant as plants

    _home, python = a_stock_install
    fsmes_home = tmp_path / "fsmes-home"
    (fsmes_home / "data").mkdir(parents=True)
    pack = standalone.packs_dir(fsmes_home) / "bottling"
    pack.mkdir(parents=True)
    (pack / "plant.toml").write_text(
        '[pack]\nformat = 1\n\n[plant]\nname = "bottling"\n\n'
        '[serve]\napi_host = "127.0.0.1"\napi_port = 8765\n', encoding="utf-8")
    standalone.fleet_file(fsmes_home).write_text('packs = ["packs/bottling"]\n',
                                                 encoding="utf-8")
    # A log line with the interpreter's Windows path in it, backslashes and
    # all, which is how the folder's name is read as a value of its own.
    logs = fsmes_home / "logs" / "bottling"
    logs.mkdir(parents=True)
    windows_path = "C:\\Users\\pjq\\AppData\\Local\\Programs\\Python\\Python314\\python.exe"
    (logs / "api.jsonl").write_text(json.dumps({
        "level": "info", "logger": "fsmes.operations",
        "timestamp": "2026-12-02T07:00:00.000000Z",
        "event": "started", "cmd": windows_path}) + "\n", encoding="utf-8")
    monkeypatch.setenv(standalone.HOME_ENV, str(fsmes_home))
    # Set and then removed, so the value `doctor` sets is taken away again
    # afterwards: a bare delenv of an absent variable records nothing to undo.
    monkeypatch.setenv(plants.REGISTRY_ENV, "")
    monkeypatch.delenv(plants.REGISTRY_ENV)
    monkeypatch.setattr("shutil.which", lambda name: str(python / "Scripts" / "fsmes.exe"))

    try:
        out = doctor.write(tmp_path / "doctor.md", home=fsmes_home).path
    finally:
        plants.environment.cache_clear()

    text = out.read_text(encoding="utf-8")
    assert "Python314" not in text
    assert "`<python>/python.exe`" in text
    assert "leak check: " in text
