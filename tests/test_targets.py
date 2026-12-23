import json
from unittest.mock import MagicMock

import pytest

import core.persistent_vars as pv
import core.targets as targets
from core.targets import Target


@pytest.fixture
def windows(monkeypatch):
    """Janelas abertas simuladas: [(hwnd, título, processo)]."""
    opened, calls = [], []

    class User32:
        minimized = set()
        front = 0
        def EnumWindows(self, cb, _):
            for hwnd, *_ in opened:
                if not cb(hwnd, 0):
                    return
        def IsWindowVisible(self, hwnd): return True
        def IsIconic(self, hwnd): return hwnd in self.minimized
        def ShowWindow(self, hwnd, cmd): calls.append(("show", hwnd, cmd))
        def SetForegroundWindow(self, hwnd):
            self.front = hwnd
            calls.append(("front", hwnd))
            return 1
        def GetForegroundWindow(self): return self.front
        def __getattr__(self, name): return MagicMock(return_value=0)

    user32 = User32()
    monkeypatch.setattr(targets, "_user32", user32)
    monkeypatch.setattr(targets.ctypes, "WINFUNCTYPE", lambda *a: (lambda f: f), raising=False)
    monkeypatch.setattr(targets, "_window_title",
                        lambda hwnd: next(t for h, t, _ in opened if h == hwnd))
    monkeypatch.setattr(targets, "_process_path",
                        lambda hwnd: next(p for h, _, p in opened if h == hwnd))
    launched = []
    monkeypatch.setattr(targets, "_shell_open", lambda what, *a: launched.append((what, *a)))
    user32.opened, user32.calls, user32.launched = opened, calls, launched
    return user32


GMAIL = dict(name="Gmail", kind="browser_url", title_hint="Caixa de entrada",
             process_hint="chrome.exe", url="https://mail.google.com/?a=1&b=2")


def test_url_opens_even_with_the_browser_on_another_page(windows):
    windows.opened.append((7, "YouTube - Google Chrome", r"C:\chrome.exe"))
    assert targets.launch_target(Target(**GMAIL))
    assert windows.launched == [("https://mail.google.com/?a=1&b=2",)]


def test_url_already_open_is_only_focused(windows):
    windows.opened += [(6, "Caixa de entrada - Bloco de notas", r"C:\notepad.exe"),
                       (7, "Caixa de entrada (3) - Google Chrome", r"C:\chrome.exe")]
    assert targets.launch_target(Target(**GMAIL))
    assert windows.launched == []
    assert ("front", 7) in windows.calls


def test_app_is_found_by_process_when_the_title_changed(windows):
    windows.opened.append((9, "Música tocando agora", r"C:\Spotify.exe"))
    assert targets.launch_target(Target(kind="app", title_hint="Spotify Premium",
                                        process_hint="spotify.exe"))
    assert ("front", 9) in windows.calls


def test_focus_keeps_a_maximized_window_maximized(windows):
    targets.focus_window(5)
    assert not [c for c in windows.calls if c[0] == "show"]
    windows.minimized = {5}
    targets.focus_window(5)
    assert ("show", 5, 9) in windows.calls


def test_app_starts_in_its_own_folder(windows):
    targets.launch_target(Target(kind="app", exe_path=r"C:\Jogo\jogo.exe", args=["-x"]))
    assert windows.launched == [(r"C:\Jogo\jogo.exe", ["-x"])]


@pytest.fixture
def var_file(tmp_path, monkeypatch):
    monkeypatch.setattr(pv, "PERSISTENT_VARS_PATH", str(tmp_path / "vars.json"))
    monkeypatch.setattr(pv, "PROFILES_DIR", str(tmp_path))
    return tmp_path / "vars.json"


def test_saved_variables_survive_a_damaged_file(var_file):
    var_file.write_text('{"$kills": 1', encoding="utf-8")     # PC desligou no meio da gravação
    assert pv.save_one("$ouro", 5)
    assert pv.load_all() == {"$ouro": 5}


def test_interrupted_save_keeps_the_previous_values(var_file, monkeypatch):
    pv.save_one("$ouro", 5)
    monkeypatch.setattr(json, "dump", MagicMock(side_effect=OSError("disco cheio")))
    pv.save_one("$ouro", 6)
    monkeypatch.undo()
    assert json.loads(var_file.read_text(encoding="utf-8")) == {"$ouro": 5}
