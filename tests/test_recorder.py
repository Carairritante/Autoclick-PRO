from types import SimpleNamespace

import pytest

import core.recorder as recorder_module
from core.recorder import MacroRecorder


class Special:
    def __init__(self, name):
        self.name = name

    def __str__(self):
        return f"Key.{self.name}"


def char(c, vk=None):
    return SimpleNamespace(char=c, vk=vk or ord(c.upper()))


class Session:
    """Grava com um relógio falso, para os tempos serem exatos."""

    def __init__(self, monkeypatch, **kwargs):
        self.now = 100.0
        monkeypatch.setattr(recorder_module.time, "monotonic", lambda: self.now)
        self.rec = MacroRecorder()
        self.rec.start(True, **kwargs)

    def after(self, ms):
        self.now += ms / 1000
        return self

    def down(self, key):
        self.rec._on_key_press(key)
        return self

    def up(self, key):
        self.rec._on_key_release(key)
        return self

    def tap(self, key, ms=50):
        return self.down(key).after(ms).up(key)

    def press(self, x, y, button="left"):
        self.rec._on_mouse_click(x, y, f"Button.{button}", True)
        return self

    def release(self, x, y, button="left"):
        self.rec._on_mouse_click(x, y, f"Button.{button}", False)
        return self

    def click(self, x, y):
        return self.press(x, y).after(50).release(x, y)

    def steps(self):
        return self.rec.stop()

    def summary(self):
        return [(s.action, s.text if s.action == "type" else s.key) for s in self.steps()]


@pytest.fixture
def session(monkeypatch):
    return Session(monkeypatch)


def test_app_hotkeys_are_not_recorded(monkeypatch):
    s = Session(monkeypatch, ignore_keys=["f10", "page up", "esc"])
    for name in ("f10", "page_up", "esc", "f5"):
        s.tap(Special(name))
    # pynput chama a tecla Esc de Key.esc
    assert s.summary() == [("key_press", "f5")]


def test_drag(session):
    step, = session.press(100, 100).after(800).release(400, 250).steps()
    assert (step.action, step.x, step.y, step.x2, step.y2) == ("drag", 100, 100, 400, 250)
    assert step.drag_duration_ms in (799, 800)


def test_double_click_keeps_total_time(session):
    a, b = session.click(5, 5).after(100).click(5, 5).after(1000).click(300, 300).steps()
    assert (a.action, b.action) == ("double_click", "click")
    assert b.delay_ms == pytest.approx(1200, abs=2)


def test_slow_clicks_stay_separate(session):
    assert [s.action for s in session.click(5, 5).after(900).click(5, 5).steps()] == ["click", "click"]


def test_held_mouse_button(session):
    down, up = session.press(5, 5, "right").after(1000).release(5, 5, "right").steps()
    assert (down.action, up.action, up.button) == ("mouse_down", "mouse_up", "right")
    assert up.delay_ms == pytest.approx(1000, abs=1)


def test_held_key_ignores_auto_repeat(session):
    w = char("w")
    session.down(w)
    for _ in range(20):
        session.after(50).down(w)
    session.up(w)
    steps = session.steps()
    assert [(s.action, s.key) for s in steps] == [("key_down", "w"), ("key_up", "w")]
    assert steps[1].delay_ms == pytest.approx(1000, abs=1)


def test_action_while_holding_a_key(session):
    session.down(char("w")).after(500).tap(Special("space")).after(500).up(char("w"))
    assert session.summary() == [("key_down", "w"), ("key_press", "space"), ("key_up", "w")]


def test_fast_typing_stays_as_simple_presses(session):
    a, b = char("a"), char("b")
    session.down(a).after(40).down(b).after(40).up(a).after(40).up(b)
    assert session.summary() == [("key_press", "a"), ("key_press", "b")]


def test_ctrl_combo_is_one_step(session):
    ctrl = Special("ctrl_l")
    session.down(ctrl).after(400).tap(char("\x03", 67)).up(ctrl)
    assert session.summary() == [("key_press", "ctrl+c")]


def test_shift_letter_becomes_uppercase_text(session):
    shift = Special("shift")
    session.down(shift).after(50).tap(char("A")).up(shift)
    assert session.summary() == [("type", "A")]


def test_alt_tab(session):
    alt = Special("alt_l")
    session.down(alt).after(50).tap(Special("tab")).up(alt)
    assert session.summary() == [("key_down", "altleft"), ("key_press", "tab"), ("key_up", "altleft")]
