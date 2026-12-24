"""Simula o Windows para os testes rodarem em qualquer sistema, sem mexer no mouse."""
import ctypes
import os
import sys
import types
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

for _name in ("keyboard", "pynput", "pynput.mouse", "pynput.keyboard",
              "pytesseract", "pystray"):
    sys.modules[_name] = MagicMock()
_pyautogui = MagicMock()
_pyautogui.FailSafeException = type("FailSafeException", (Exception,), {})
sys.modules["pyautogui"] = _pyautogui

if not hasattr(ctypes, "windll"):
    ctypes.windll = MagicMock()
if sys.platform != "win32":
    ctypes.WINFUNCTYPE = MagicMock()


class FakeDriver:
    """Registra as ações em vez de executá-las."""

    def __init__(self) -> None:
        self.pos = (500, 500)
        self.log: list[tuple] = []

    def get_position(self):
        return self.pos

    def perform_click(self, *args, **kwargs):
        self.log.append(("click", *args[:2]))

    def perform_type(self, kind, value):
        self.log.append((kind, value))

    def window_exists(self, hwnd):
        return True

    def find_window(self, hwnd, title):
        return hwnd

    def has_opencv(self):
        return True

    has_tesseract = has_opencv

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: self.log.append((name, *a, *k.values()))


@pytest.fixture
def driver():
    return FakeDriver()


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    """Pasta de perfis isolada: os testes nunca tocam nos perfis reais."""
    import core.paths as paths
    for name in dir(paths):
        value = getattr(paths, name)
        if name.endswith("_PATH") and isinstance(value, str):
            monkeypatch.setattr(paths, name, str(tmp_path / os.path.basename(value)))
    monkeypatch.setattr(paths, "PROFILES_DIR", str(tmp_path))
    for module in list(sys.modules.values()):
        if isinstance(module, types.ModuleType) and module.__name__.startswith(("core.", "ui.")):
            for name in ("PROFILES_DIR", "SESSION_PATH", "SCHEDULER_PATH", "NTFY_CONFIG_PATH",
                         "HOTSTRINGS_PATH", "ONBOARDING_PATH", "PERSISTENT_VARS_PATH",
                         "WINDOW_PATH", "ERROR_LOG_PATH"):
                if hasattr(module, name):
                    monkeypatch.setattr(module, name, getattr(paths, name))
    return tmp_path
