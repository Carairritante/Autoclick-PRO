"""Confere o motor em um Windows de verdade. Pulado nos outros sistemas."""
import ctypes
import sys
import time

import pytest

if sys.platform != "win32":
    pytest.skip("só no Windows", allow_module_level=True)

from core.driver import _CF_DIB, _VK_MAP, WindowsDriver

user32 = ctypes.windll.user32


@pytest.fixture
def windows():
    return WindowsDriver()


def is_down(vk):
    time.sleep(0.05)
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


@pytest.mark.parametrize("name", ["w", "5", "shift", "ctrl", "space", "page up", "left", "delete", "f8", ";", "-"])
def test_the_right_key_is_pressed(windows, name):
    vk = windows._key(name)[1]
    windows.perform_key_down(name)
    try:
        assert is_down(vk)
    finally:
        windows.perform_key_up(name)
    assert not is_down(vk)


@pytest.mark.parametrize("name", ["pause", "scrolllock"])
def test_other_keys_do_not_toggle_num_lock(windows, name):
    before = user32.GetKeyState(_VK_MAP["numlock"]) & 1
    windows.perform_type("key", name)
    time.sleep(0.05)
    assert user32.GetKeyState(_VK_MAP["numlock"]) & 1 == before


def test_clipboard_text_survives_a_paste(windows, monkeypatch):
    monkeypatch.setattr(windows, "perform_type", lambda *a: None)
    assert windows.set_clipboard_text("copiei isto: ção 😀")
    assert windows.paste_text("colado")
    assert windows.get_clipboard_text() == "copiei isto: ção 😀"


def test_copied_image_survives_a_paste(windows, monkeypatch):
    pasted = []
    monkeypatch.setattr(windows, "perform_type", lambda *a: pasted.append(windows.get_clipboard_text()))
    image = (40).to_bytes(4, "little") + (1).to_bytes(4, "little") * 2 + b"\x01\x00\x20\x00" + bytes(24) + b"\x10\x20\x30\x00"
    assert windows._write_clipboard({_CF_DIB: image})
    assert windows.paste_text("colado")
    assert pasted == ["colado"]
    assert windows.save_clipboard()[_CF_DIB][:len(image)] == image


def test_closed_window_is_noticed(windows):
    assert windows.window_exists(user32.GetDesktopWindow())
    assert not windows.window_exists(0x7FFFFFF0)
