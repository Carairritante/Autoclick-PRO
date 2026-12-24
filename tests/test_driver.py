import base64
import sys
from unittest.mock import MagicMock

import pytest

import core.driver as driver_module


@pytest.mark.parametrize("area", [
    (0, 0, 1920, 1080),
    (0, 0, 3840, 1080),          # segundo monitor à direita
    (-1920, -300, 4480, 1740),   # segundo monitor à esquerda e acima
])
def test_coordinates_hit_the_exact_pixel_on_every_monitor(monkeypatch, area):
    left, top, width, height = area
    metrics = {76: left, 77: top, 78: width, 79: height}
    windll = MagicMock()
    windll.user32.GetSystemMetrics.side_effect = metrics.get
    monkeypatch.setattr(driver_module.ctypes, "windll", windll)
    drv = driver_module.WindowsDriver.__new__(driver_module.WindowsDriver)
    for x, y in [(left, top), (0, 0), (777, 555), (left + width - 1, top + height - 1)]:
        nx, ny = drv._normalize_coords(x, y)
        assert 0 <= nx <= 65535 and 0 <= ny <= 65535
        assert left + nx * width // 65536 == x
        assert top + ny * height // 65536 == y


def test_moves_use_the_whole_virtual_desktop():
    assert driver_module._MOUSEEVENTF_MOVE_ABS == 0x0001 | 0x8000 | 0x4000


@pytest.fixture
def windows(monkeypatch):
    """Driver real sobre um Windows simulado; windows.windll guarda as chamadas."""
    windll = MagicMock()
    monkeypatch.setattr(driver_module.ctypes, "windll", windll)
    drv = driver_module.WindowsDriver.__new__(driver_module.WindowsDriver)
    drv.windll = windll
    return drv


def test_emoji_is_sent_as_two_utf16_units(windows):
    sent = []
    windows.windll.user32.SendInput.side_effect = lambda n, inputs, size: sent.extend(
        (item.ki.wScan, item.ki.dwFlags & 0x0002) for item in inputs)
    windows.perform_type("char", "😀")
    assert sent == [(0xD83D, 0), (0xDE00, 0), (0xD83D, 2), (0xDE00, 2)]


def test_line_break_presses_enter_once(windows, monkeypatch):
    pressed, typed = [], []
    monkeypatch.setattr(windows, "_send_scancode", lambda key, *a, **k: pressed.append(key),
                        raising=False)
    monkeypatch.setattr(windows, "_send_unicode", typed.append)
    for char in "a\r\nb":
        windows.perform_type("char", char)
    assert typed == ["a", "b"] and len(pressed) == 1


@pytest.mark.parametrize("button, double, messages", [
    ("left", True, [0x0201, 0x0202, 0x0203, 0x0202]),
    ("middle", False, [0x0207, 0x0208]),
    ("right", False, [0x0204, 0x0205]),
])
def test_background_click_messages(windows, button, double, messages):
    windows._post_click(1, driver_module._POINT(5, 6), button, double, burst=1)
    calls = windows.windll.user32.PostMessageW.call_args_list
    assert [c.args[1] for c in calls] == messages
    assert {c.args[3] for c in calls} == {(6 << 16) | 5}


def test_pixel_outside_the_screen_is_not_white(windows):
    windows.windll.gdi32.GetPixel.return_value = -1     # CLR_INVALID
    with pytest.raises(OSError):
        windows.get_pixel_color(9999, 9999)


WORDS = {   # uma entrada por palavra, como o Tesseract devolve
    "text": ["GAME", "OVER", "", "Continuar", "GAME"],
    "conf": [95, 90, -1, 99, 80],
    "left": [100, 160, 0, 100, 300], "top": [50, 52, 0, 200, 400],
    "width": [50, 60, 0, 90, 50], "height": [20, 20, 0, 20, 20],
    "block_num": [1, 1, 1, 1, 2], "par_num": [1, 1, 1, 1, 1], "line_num": [1, 1, 2, 2, 1],
}


@pytest.mark.parametrize("text, mode, box", [
    ("game over", "contains", (100 - 1920, 50, 120, 22)),
    ("GAME OVER", "exact", (100 - 1920, 50, 120, 22)),
    ("continuar", "exact", (100 - 1920, 200, 90, 20)),
    ("ontin", "contains", (100 - 1920, 200, 90, 20)),
    ("ontin", "exact", None),
    ("over continuar", "contains", None),       # linhas diferentes
    (r"^GAME$", "regex", (100 - 1920, 50, 50, 20)),
])
def test_text_is_found_on_the_left_monitor(windows, monkeypatch, text, mode, box):
    monkeypatch.setitem(sys.modules, "pytesseract", MagicMock(image_to_data=lambda *a, **k: WORDS))
    monkeypatch.setattr(windows, "grab_screen", lambda region=None: "imagem")
    monkeypatch.setattr(windows, "virtual_screen", lambda: (-1920, 0, 3840, 1080))
    assert windows.find_text_on_screen(text, match_mode=mode) == box


def test_image_is_found_on_the_left_monitor(windows, monkeypatch):
    found = MagicMock(left=10, top=20, width=30, height=40)
    monkeypatch.setattr(driver_module.pyautogui, "locate", lambda *a, **k: found)
    monkeypatch.setattr(windows, "grab_screen", lambda region=None: "imagem")
    monkeypatch.setattr(windows, "virtual_screen", lambda: (-1920, -100, 3840, 1180))
    image = base64.b64encode(b"x").decode()
    monkeypatch.setattr("PIL.Image.open", lambda f: MagicMock())
    assert windows.find_image_on_screen(image) == (-1910, -80, 30, 40)
    assert windows.find_image_on_screen(image, region=(500, 600, 100, 100)) == (510, 620, 30, 40)
