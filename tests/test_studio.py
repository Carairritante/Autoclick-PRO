"""Testes da interface Estúdio. Pulados se não houver PySide6."""
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.macro_schema import MacroScript, MacroStep, StopCondition, UIProfile, profile_to_dict, script_from_dict
from core.scheduler import ScheduleRule
from studio import controller as controller_module, dialogs, window as window_module
from studio.schema import ACTIONS, STEP_FIELDS, build_step, side_note, start_values, summary
from studio.theme import theme
from studio.widgets import Motion
from tests.conftest import FakeDriver
from ui.templates import TEMPLATES


@pytest.fixture(scope="session")
def qt():
    app = QApplication.instance() or QApplication([])
    Motion.enabled = False
    return app


@pytest.fixture
def make_app(qt, profiles, monkeypatch):
    monkeypatch.setattr(controller_module, "WindowsDriver", FakeDriver)
    monkeypatch.setattr(controller_module.multi_roblox, "enable", lambda: True)
    opened = []

    def make():
        app = controller_module.Controller()
        app.toasts = []
        app.toast.connect(lambda text, _level: app.toasts.append(text))
        app.start()
        opened.append(app)
        return app

    yield make
    for app in opened:
        app.shutdown()


@pytest.fixture
def make_window(make_app):
    windows = []

    def make():
        window = window_module.Window(make_app())
        window.show()
        windows.append(window)
        return window

    yield make
    for window in windows:
        window.tray.hide()
        window.hide()
        window.deleteLater()


def wait_until(condition, seconds=3):
    limit = time.monotonic() + seconds
    while not condition() and time.monotonic() < limit:
        QTest.qWait(5)
    assert condition()


def fake_runner(app, paused=False):
    runner = MagicMock(is_paused=paused, is_running=True)
    app.runner = MagicMock()
    app.runner.get_sequential_runner.return_value = runner
    return runner


def write_slot(app, slot, key, **script):
    data = profile_to_dict(MacroScript(macro_steps=[{"action": "key_press", "key": key}], **script), UIProfile())
    controller_module.write_json(app.slot_path(slot), data | {"slot_name": "farm"})


# ── passos ─────────────────────────────────────────────────────
@pytest.mark.parametrize("action", list(ACTIONS))
def test_editing_a_step_without_changes_keeps_it_equal(action):
    step = build_step(action, start_values(STEP_FIELDS[action], MacroStep)) if action in STEP_FIELDS \
        else MacroStep(action)
    if action in STEP_FIELDS:
        assert build_step(action, start_values(STEP_FIELDS[action], MacroStep, step), step) == step
    assert "".join(text for text, _bold in summary(step))
    assert isinstance(side_note(step), str)


def test_every_action_of_the_classic_editor_exists():
    pytest.importorskip("tkinter")
    from ui.step_dialog import ACTION_LABELS
    assert set(ACTION_LABELS) <= set(ACTIONS)


# ── sessão e perfis ────────────────────────────────────────────
def test_session_comes_back_after_restart(make_app):
    app = make_app()
    app.steps = [MacroStep("click", x=1, y=2)]
    app.stops = [StopCondition(type="var", var_name="x")]
    app.script.rep_mode, app.script.rep_seconds = "time", "90"
    app.script.type_text = "olá"
    app.prefs.hk_clk = "f3"
    app.shutdown()
    again = make_app()
    assert again.steps == app.steps and again.stops == app.stops
    assert (again.script.rep_mode, again.script.rep_seconds, again.script.type_text) == ("time", "90", "olá")
    assert again.prefs.hk_clk == "f3"


def test_corrupted_session_is_kept_aside(make_app, profiles):
    (profiles / "session.json").write_text("{quebrado", encoding="utf-8")
    app = make_app()
    assert app.steps == []
    assert (profiles / "session.json.corrompido").read_text(encoding="utf-8") == "{quebrado"


def test_loading_a_slot_does_not_change_hotkeys(make_app):
    app = make_app()
    write_slot(app, 2, "a")
    app.prefs.hk_clk = "f3"
    app.load_slot(2)
    assert app.steps[0].key == "a" and app.slot_names[1] == "farm" and app.prefs.hk_clk == "f3"


def test_broken_file_changes_nothing(make_app, tmp_path):
    app = make_app()
    app.steps = [MacroStep("click", x=1, y=2)]
    bad = tmp_path / "ruim.json"
    bad.write_text("[1, 2]", encoding="utf-8")
    assert not app.load_file(str(bad))
    assert len(app.steps) == 1


# ── execução ───────────────────────────────────────────────────
def test_clicks_stop_at_the_chosen_count(make_app):
    app = make_app()
    app.script.rep_mode, app.script.rep_count = "count", "3"
    app.set_interval(1)
    app.start_clicking()
    wait_until(lambda: not app.clicking)
    assert app.clicks == 3


def test_clicks_stop_after_the_chosen_time(make_app):
    app = make_app()
    app.script.rep_mode, app.script.rep_seconds = "time", "1"
    app.set_interval(20)
    app.start_clicking()
    QTest.qWait(400)
    assert app.clicking
    wait_until(lambda: not app.clicking)


def test_restarting_is_not_stopped_by_the_previous_run(make_app):
    app = make_app()
    app.set_interval(1)
    for _ in range(5):
        app.start_clicking()
        app.stop_clicking()
    app.start_clicking()
    QTest.qWait(80)
    assert app.clicking


def test_macro_highlights_steps_and_finishes(make_app):
    app = make_app()
    app.steps = [MacroStep("wait", delay_ms=1), MacroStep("set_var", var_name="x", var_value="7")]
    app.script.macro_rep_mode, app.script.macro_rep_count = "count", "1"
    seen = []
    app.step_active.connect(seen.append)
    assert app.start_macro()
    wait_until(lambda: not app.macro_running)
    assert seen[-1] == -1 and {0, 1} <= set(seen)
    assert app.variables == {"x": "7"}


def test_schedule_runs_without_replacing_the_open_macro(make_app):
    app = make_app()
    write_slot(app, 1, "a", macro_rep_mode="count", macro_rep_count="3")
    app.steps = [MacroStep("click", x=1, y=2)]
    runner = fake_runner(app)
    app.fire_rule(ScheduleRule(name="noite", macro_target="1"))
    call = runner.start.call_args.kwargs
    assert call["steps"][0].key == "a" and call["repeat_count"] == 3 and call["on_step"] is None
    assert app.steps[0].action == "click" and app.external == "noite"


def test_phone_pause_and_resume_do_not_toggle(make_app):
    app = make_app()
    app.remote.reply = MagicMock()
    runner = fake_runner(app, paused=True)
    app.macro_running = True
    app.remote.handle("pause")
    runner.resume.assert_not_called()
    app.remote.handle("resume")
    runner.resume.assert_called_once()


def test_phone_runs_a_slot_by_name(make_app):
    app = make_app()
    write_slot(app, 3, "b")
    app.slot_names[2] = "Farm"
    app.remote.reply = MagicMock()
    runner = fake_runner(app)
    app.remote.handle("run", "farm")
    assert runner.start.call_args.kwargs["steps"][0].key == "b"


def test_undo_restores_moved_and_removed_steps(make_app):
    app = make_app()
    for key in "abc":
        app.add_step(MacroStep("key_press", key=key))
    app.move_step(0, 2)
    assert [s.key for s in app.steps] == ["b", "c", "a"]
    app.remove_step(0)
    app.undo()
    app.undo()
    assert [s.key for s in app.steps] == ["a", "b", "c"]


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.id)
def test_every_example_opens_a_screen(make_app, template):
    app = make_app()
    assert app.apply_template(template) in range(4)
    script_from_dict(app.profile())


# ── janela ─────────────────────────────────────────────────────
def test_all_screens_open_in_both_themes(make_window):
    window = make_window()
    for mode in ("light", "dark"):
        window.set_theme(mode)
        assert theme.mode == mode
        for index, page in enumerate(window.pages.pages):
            window.go(index)
            assert page.isVisible() and not window.grab().isNull()


def test_animated_transitions_run_to_the_end(make_window, monkeypatch):
    monkeypatch.setattr(Motion, "enabled", True)
    window = make_window()
    window.go(5)
    cover = window.pages._cover
    assert cover.isVisible()
    window.set_theme("light")
    sheet = dialogs.confirm(window, "Título", "Texto", "Ok", lambda: None)
    gone = []
    sheet.destroyed.connect(lambda: gone.append(True))
    wait_until(lambda: not cover.isVisible())
    sheet.cancel()
    wait_until(lambda: gone)


def test_theme_and_size_come_back(make_window, profiles):
    window = make_window()
    window.set_theme("light")
    saved = json.loads((profiles / "window.json").read_text(encoding="utf-8"))
    assert saved["theme"] == "light" and saved["w"] == window.width()
    theme.set_mode("dark")
    make_window()
    assert theme.mode == "light"


def test_step_panel_adds_and_edits(make_window):
    window = make_window()
    window.go(2)
    page = window.pages.current
    sheet = dialogs.step_sheet(window, "wait").open(page._insert)
    sheet.form.put(delay_ms=250)
    sheet.accept()
    assert window.app.steps[0].action == "wait"
    sheet = dialogs.step_sheet(window, "key_press").open(page._insert)
    sheet.form.put(key="")
    sheet.accept()
    assert len(window.app.steps) == 1 and sheet.error.text()     # falta a tecla: não fecha


def test_every_step_panel_opens(make_window):
    window = make_window()
    for action in STEP_FIELDS:
        sheet = dialogs.step_sheet(window, action).open()
        assert sheet.isVisible(), action
        sheet.cancel()


def test_dragging_a_step_moves_it(make_window):
    window = make_window()
    window.app.steps = [MacroStep("key_press", key=k) for k in "abcd"]
    window.app.steps_changed.emit()
    window.go(2)
    steps = window.pages.current.list
    row = steps.HEIGHT
    QTest.mousePress(steps, Qt.MouseButton.LeftButton, pos=QPoint(120, row // 2))
    QTest.mouseMove(steps, QPoint(120, row))
    QTest.mouseMove(steps, QPoint(120, 2 * row + row // 2))
    QTest.mouseRelease(steps, Qt.MouseButton.LeftButton, pos=QPoint(120, 2 * row + row // 2))
    assert [s.key for s in window.app.steps] == ["b", "c", "a", "d"]


def test_click_on_the_stop_button_is_left_out_of_the_recording(make_window):
    window = make_window()
    window.go(2)
    button = window.pages.current.record
    center = button.mapToGlobal(button.rect().center())
    app = window.app
    app.recording = True
    app.recorder = MagicMock()
    app.recorder.stop.return_value = [MacroStep("click", x=1, y=1), MacroStep("click", x=center.x(), y=center.y())]
    app.toggle_recording(window.pages.current.clicked_record)
    assert [s.x for s in app.steps] == [1]


def test_choosing_a_key_does_not_start_anything(make_app, monkeypatch):
    app = make_app()
    keyboard = MagicMock()
    monkeypatch.setattr(controller_module, "keyboard", keyboard)
    app.bind_hotkeys()
    keyboard.reset_mock()
    heard = []
    app.listen_key(heard.append)
    assert keyboard.remove_hotkey.call_count == 6 and not keyboard.add_hotkey.called
    keyboard.hook.call_args.args[0](SimpleNamespace(event_type="down", name="f4"))
    assert heard == ["f4"] and keyboard.add_hotkey.call_count == 6


def test_closing_keeps_running_and_quit_saves(make_window, profiles, monkeypatch):
    window = make_window()
    monkeypatch.setattr(window.tray, "isSystemTrayAvailable", lambda: True, raising=False)
    window.close()
    assert not window._quitting and not window.isVisible()
    window.bring_back()
    assert window.isVisible()
    window.app.script.type_text = "guardado"
    window.app.save_session()
    assert "guardado" in (profiles / "session.json").read_text(encoding="utf-8")



def test_close_request_saves_and_quits(make_window, monkeypatch):
    """O instalador pede para o app aberto fechar antes de atualizar."""
    from studio import app as app_module
    window = make_window()
    asked = []
    monkeypatch.setattr(app_module, "CLOSE_CHANNEL", "AutoClickPro_Teste")
    assert not app_module.close_running_instance()
    app_module._listen(window, app_module.CLOSE_CHANNEL, lambda: asked.append(1))
    assert app_module.close_running_instance()
    wait_until(lambda: asked)
