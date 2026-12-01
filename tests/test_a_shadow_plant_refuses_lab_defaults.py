"""A plant in shadow mode will not start on lab defaults, and says why in one sentence.

Shadow mode is how this MES is put beside a real plant, so a lab password
left in place there is an account anyone can guess on a plant's network.
Without shadow mode the laptop demo and the lab still start, with the warning
in the log they have always had.
"""

import logging
import subprocess
import sys

import pytest

from fsmes import shadow
from fsmes.api.app import create_app
from fsmes.config import get_settings

LAB_ENV = ("MES_ADMIN_PASSWORD", "MES_OPERATOR_PASSWORD", "MES_SECRET_KEY",
           "FSMES_AGENT_PASSWORD", "FSMES_ANALYST_PASSWORD", "FSMES_WALK_PASSWORD")
OWN = {
    "MES_ADMIN_PASSWORD": "plant-admin-7f3",
    "MES_OPERATOR_PASSWORD": "plant-operator-7f3",
    "MES_SECRET_KEY": "a-key-of-this-plants-own-7f3",
    "FSMES_AGENT_PASSWORD": "plant-agent-7f3",
    "FSMES_ANALYST_PASSWORD": "plant-analyst-7f3",
    "FSMES_WALK_PASSWORD": "plant-walk-7f3",
}


@pytest.fixture()
def fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _environment(monkeypatch, *, shadow_on: bool, own: dict):
    for name in LAB_ENV:
        monkeypatch.delenv(name, raising=False)
    for name, value in own.items():
        monkeypatch.setenv(name, value)
    if shadow_on:
        monkeypatch.setenv("MES_SHADOW", "true")
        monkeypatch.setenv("MES_ERP_MODE", "off")
        monkeypatch.setenv("MES_UNS_MODE", "off")
    else:
        monkeypatch.delenv("MES_SHADOW", raising=False)
    get_settings.cache_clear()


def test_a_shadow_plant_with_every_lab_default_names_each_setting_and_no_password(monkeypatch, fresh_settings):
    _environment(monkeypatch, shadow_on=True, own={})
    with pytest.raises(shadow.ShadowMisconfigured) as caught:
        create_app()
    message = str(caught.value)
    assert message.startswith("MES_SHADOW is on")
    for name in LAB_ENV:
        assert name in message, name
    for password in ("admin)", "operator)", "agent-lab-only", "analyst-lab-only", "walk-lab-only"):
        assert password not in message
    assert message.count(".") <= 3 and "\n" not in message


@pytest.mark.parametrize("left_in_place", LAB_ENV)
def test_one_lab_default_left_in_place_is_enough_to_stop_a_shadow_plant(monkeypatch, fresh_settings, left_in_place):
    own = {name: value for name, value in OWN.items() if name != left_in_place}
    _environment(monkeypatch, shadow_on=True, own=own)
    with pytest.raises(shadow.ShadowMisconfigured) as caught:
        create_app()
    assert left_in_place in str(caught.value)
    assert all(name not in str(caught.value) for name in own)


def test_the_lab_secret_key_counts_as_a_lab_default_in_shadow_mode(monkeypatch, fresh_settings):
    from fsmes import identity

    _environment(monkeypatch, shadow_on=True, own={**OWN, "MES_SECRET_KEY": "x" + identity.LAB_KEY_SUFFIX})
    with pytest.raises(shadow.ShadowMisconfigured, match="MES_SECRET_KEY"):
        create_app()


def test_a_shadow_plant_with_settings_of_its_own_starts(monkeypatch, fresh_settings):
    _environment(monkeypatch, shadow_on=True, own=OWN)
    assert create_app() is not None


def test_without_shadow_mode_the_lab_defaults_still_start_with_a_warning(monkeypatch, fresh_settings, caplog):
    _environment(monkeypatch, shadow_on=False, own={})
    with caplog.at_level(logging.WARNING, logger="fsmes.security"):
        assert create_app() is not None
    said = " ".join(record.getMessage() for record in caplog.records)
    assert "well-known credentials in use" in said
    assert "MES_SECRET_KEY (empty" in said


def _fsmes(env_extra: dict, tmp_path):
    """`fsmes run-api` as a person runs it, through the console script's own entry."""
    import os

    env = {k: v for k, v in os.environ.items() if k not in LAB_ENV and not k.startswith("MES_")}
    env.update({"MES_DATABASE_URL": f"sqlite:///{tmp_path / 'shadow.db'}", "MES_API_PORT": "1",
                "PYTHONIOENCODING": "utf-8"})
    env.update(env_extra)
    return subprocess.run([sys.executable, "-c", "from fsmes.cli import run; run()", "run-api"],
                          env=env, cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=120)


def test_fsmes_run_api_in_shadow_with_lab_passwords_stops_with_one_sentence_and_no_traceback(tmp_path):
    done = _fsmes({"MES_SHADOW": "true", "MES_ERP_MODE": "off", "MES_UNS_MODE": "off"}, tmp_path)
    said = done.stdout + done.stderr
    assert done.returncode == 2, said
    assert "Traceback" not in said
    assert said.strip().startswith("fsmes cannot start: MES_SHADOW is on")
    assert "MES_ADMIN_PASSWORD" in said


def test_fsmes_run_api_in_shadow_with_a_live_erp_stops_with_one_sentence_and_no_traceback(tmp_path):
    done = _fsmes({"MES_SHADOW": "true", "MES_ERP_MODE": "erpnext", "MES_UNS_MODE": "off"}, tmp_path)
    said = done.stdout + done.stderr
    assert done.returncode == 2, said
    assert "Traceback" not in said
    assert said.strip().startswith("fsmes cannot start: MES_SHADOW is on")
    assert "MES_ERP_MODE" in said


def test_fsmes_run_api_in_shadow_with_a_broker_stops_with_one_sentence_and_no_traceback(tmp_path):
    done = _fsmes({"MES_SHADOW": "true", "MES_ERP_MODE": "off", "MES_UNS_MODE": "mqtt"}, tmp_path)
    said = done.stdout + done.stderr
    assert done.returncode == 2, said
    assert "Traceback" not in said
    assert "MES_UNS_MODE" in said
