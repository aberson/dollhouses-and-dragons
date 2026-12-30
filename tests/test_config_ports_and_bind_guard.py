"""Port settings, the shared loopback-name set, and two small cleanups (C19).

1. ``host_guard.py`` and ``bind_guard.py`` use one loopback-name set.
2. A non-numeric or out-of-range ``DND_PORT`` / ``DND_DEV_PORT`` error names the variable;
   ``--port`` is range-checked.
3. ``bind_guard.py`` does not re-export ``pin_is_set``.
4. ``Engine.open_session``'s docstring says it is for startup recovery only.
"""

from __future__ import annotations

import inspect
import re

import pytest

from dnd import main as main_module
from dnd.api import host_guard
from dnd.config import REPO_ROOT, load_settings, parse_port
from dnd.core import bind_guard
from dnd.game.engine import Engine

# --- 1: one loopback-name set ------------------------------------------------------------------


def test_c19_host_guard_derives_its_loopback_names_from_the_bind_guard_set() -> None:
    assert host_guard.LOOPBACK_HOSTS is bind_guard.LOOPBACK_HOSTS
    unbracketed = {name.strip("[]") for name in host_guard.LOOPBACK_NAMES}
    assert unbracketed == set(bind_guard.LOOPBACK_HOSTS)
    assert set(host_guard.LOOPBACK_NAMES) == {"127.0.0.1", "localhost", "[::1]"}
    # Every loopback name reaches the Host allow-list with the server port.
    allowed = host_guard.allowed_hosts(8420, lan_ip=None, bind_host="127.0.0.1")
    assert {f"{n}:8420" for n in host_guard.LOOPBACK_NAMES} <= allowed


def test_c19_no_second_hand_kept_loopback_list_in_host_guard() -> None:
    source = (REPO_ROOT / "src" / "dnd" / "api" / "host_guard.py").read_text(encoding="utf-8")
    code = re.sub(r'""".*?"""', "", source, flags=re.DOTALL)
    code = "\n".join(line.split("#", 1)[0] for line in code.splitlines())
    for literal in ('"localhost"', '"127.0.0.1"', '"[::1]"', '"::1"'):
        assert literal not in code, literal


# --- 2: port errors name the variable; --port is range-checked ----------------------------------


@pytest.mark.parametrize("name", ["DND_PORT", "DND_DEV_PORT"])
@pytest.mark.parametrize("raw", ["abc", "84.20", "8420x", "0x20", "-"])
def test_c19_a_non_numeric_port_variable_is_named_in_the_error(
    monkeypatch: pytest.MonkeyPatch, name: str, raw: str
) -> None:
    monkeypatch.setenv(name, raw)
    with pytest.raises(ValueError) as info:
        load_settings()
    assert name in str(info.value)
    assert repr(raw) in str(info.value)


@pytest.mark.parametrize("name", ["DND_PORT", "DND_DEV_PORT"])
@pytest.mark.parametrize("raw", ["0", "65536", "-1", "70000"])
def test_c19_an_out_of_range_port_variable_is_named_in_the_error(
    monkeypatch: pytest.MonkeyPatch, name: str, raw: str
) -> None:
    monkeypatch.setenv(name, raw)
    with pytest.raises(ValueError, match=name):
        load_settings()


@pytest.mark.parametrize("raw, value", [("1", 1), ("65535", 65535), (" 8420 ", 8420)])
def test_c19_port_boundaries_are_accepted(raw: str, value: int) -> None:
    assert parse_port(raw, "X") == value


@pytest.mark.parametrize("raw", ["0", "65536", "-5", "abc", "", "1e3"])
def test_c19_port_option_is_range_checked(
    raw: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DND_PORT", raising=False)
    with pytest.raises(SystemExit) as info:
        main_module.parse_args(["--port", raw])
    assert info.value.code == 2
    assert "--port" in capsys.readouterr().err


@pytest.mark.parametrize("raw, value", [("1", 1), ("65535", 65535), ("9000", 9000)])
def test_c19_port_option_accepts_the_range(
    raw: str, value: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DND_PORT", raising=False)
    assert main_module.parse_args(["--port", raw]).port == value


# --- 3 and 4 ----------------------------------------------------------------------------------


def test_c19_bind_guard_no_longer_re_exports_pin_is_set() -> None:
    assert not hasattr(bind_guard, "pin_is_set")
    assert "pin_is_set" not in bind_guard.__all__


def test_c19_open_session_docstring_says_startup_recovery_only() -> None:
    doc = " ".join((inspect.getdoc(Engine.open_session) or "").split())
    assert "startup recovery only" in doc
    assert "no request handler calls it" in doc
