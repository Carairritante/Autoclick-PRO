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
