"""Atalhos de texto, com os eventos que a biblioteca keyboard entrega no Windows."""
import json
import time
from types import SimpleNamespace

import pytest

from core.hotstrings import HotstringManager

SCAN = {"shift": 42, "right shift": 54, "ctrl": 29, "alt": 56, "alt gr": 541, "caps lock": 58}


@pytest.fixture
def manager(driver, monkeypatch):
    driver.paste_text = lambda text, **k: driver.log.append(("paste", text)) or True
    mgr = HotstringManager(driver)
    mgr.set_all([{"trigger": ":em:", "expand": "eu@exemplo.com"},
                 {"trigger": "vc", "expand": "você"}])
    return mgr


def event(kind, name):
    return SimpleNamespace(event_type=kind, name=name, scan_code=SCAN.get(name, 0))


def tap(mgr, name, *held):
    for key in held:
        mgr._on_key(event("down", key))
    mgr._on_key(event("down", name))
    mgr._on_key(event("up", name))
    for key in held:
        mgr._on_key(event("up", key))


def pasted(driver, timeout=0.5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = [v for k, v in driver.log if k == "paste"]
        if found:
            return found
        time.sleep(0.01)
    return []


@pytest.mark.parametrize("shift", ["shift", "right shift"])
def test_trigger_with_shift_expands(manager, driver, shift):
    tap(manager, ":", shift)      # os dois-pontos exigem Shift no teclado brasileiro
    tap(manager, "e")
    tap(manager, "m")
    tap(manager, ":", shift)
    assert pasted(driver) == ["eu@exemplo.com"]


def test_shift_is_released_before_pasting(manager, driver):
    for name in (":", "e", "m"):
        tap(manager, name)
    manager._on_key(event("down", "shift"))
    manager._on_key(event("down", ":"))     # Shift ainda apertado: Ctrl+V viraria Ctrl+Shift+V
    assert pasted(driver)
    released = driver.log.index(("perform_key_up", "shift"))
    assert released < driver.log.index(("paste", "eu@exemplo.com"))


def test_ctrl_combo_is_not_typed_text(manager, driver):
    tap(manager, "v", "ctrl")
    tap(manager, "c")
    assert pasted(driver, 0.2) == []


def test_arrow_still_clears_the_buffer(manager, driver):
    tap(manager, "v")
    tap(manager, "left")
    tap(manager, "c")
    assert pasted(driver, 0.2) == []


@pytest.mark.parametrize("content", ["{", "{}", '["x", {"trigger": "a", "expand": "b"}]'])
def test_damaged_file_does_not_break_loading(manager, tmp_path, content):
    path = tmp_path / "hotstrings.json"
    path.write_text(content, encoding="utf-8")
    manager.load(str(path))
    assert all(isinstance(h, dict) for h in manager.get_all())
    json.dumps(manager.get_all())
