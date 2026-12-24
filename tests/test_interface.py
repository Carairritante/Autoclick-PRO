"""Testes das telas: teclas, painéis, campos e o botão Começar. Pulados se não houver PySide6."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from core.macro_schema import MacroStep, StopCondition
from core.ntfy_client import Monitor
from core.scheduler import ScheduleRule
from studio import dialogs, hotkeys as hotkeys_module
from studio.pages.macro import block_problems
from studio.pages.typing import preview
from studio.schema import problem
from studio.widgets import Btn, NumField, Sheet
from tests.test_studio import make_app, make_window, qt, wait_until, write_slot  # noqa: F401
from ui.templates import TEMPLATES

CODES = {"f6": 64, "f8": 66, "f9": 67, "w": 17, "a": 30, "c": 46, "ctrl": 29, "shift": 42, "win": 91, "enter": 28,
         "delete": 83, "esc": 1}


@pytest.fixture
def keys(monkeypatch):
    """Teclado falso: `keys("f6")` aperta, `keys("f6", "up")` solta, em todos os ganchos ligados."""
    hooks = []
    library = MagicMock()
    library.hook.side_effect = lambda fn: hooks.append(fn) or fn
    library.unhook.side_effect = hooks.remove
    library.key_to_scan_codes.side_effect = ValueError
    monkeypatch.setattr(hotkeys_module, "keyboard", library)

    def send(name, kind="down", **extra):
        event = SimpleNamespace(event_type=kind, name=extra.get("name", name), is_keypad=extra.get("is_keypad", False),
                                scan_code=extra.get("scan", CODES.get(name, 200)))
        for hook in list(hooks):
            hook(event)

    send.hooks = hooks
    yield send
    QTest.qWait(170)              # o bloqueio das teclas na janela sai um pouco depois


def tap(keys, name):
    keys(name)
    keys(name, "up")


def bound(keys, **always):
    fired = []
    hotkeys = hotkeys_module.Hotkeys()
    hotkeys.bind((key.replace("_", "+"), lambda k=key: fired.append(k), on) for key, on in always.items())
    return fired


def sheets(window):
    return [s for s in window.findChildren(Sheet) if s.isVisible() and not s._closing]


def button(parent, text):
    return next(b for b in parent.findChildren(Btn) if b.text() == text and b.isVisible())


# ── teclas do app ──────────────────────────────────────────────
def test_holding_a_hotkey_fires_once(keys):
    fired = bound(keys, f6=False)
    for _ in range(5):
        keys("f6")
    assert fired == ["f6"]
    keys("f6", "up")
    keys("f6")
    assert fired == ["f6", "f6"]


def test_hotkeys_work_while_other_keys_are_held(keys):
    fired = bound(keys, f8=True, f6=False)
    keys("w")
    keys("f8")
    keys("ctrl")
    keys("f6")                    # Ctrl+F6 é de outro programa
    keys("f8", "up")
    keys("f8")                    # parar vale sempre
    assert fired == ["f8", "f8"]


def test_combination_wins_over_the_single_key(keys):
    fired = bound(keys, f6=False, ctrl_f6=False)
    keys("ctrl")
    keys("f6")
    assert fired == ["ctrl_f6"]


@pytest.mark.parametrize("event, name", [
    (dict(name="seta acima", scan=72), "up"), (dict(name="page up", scan=73), "pageup"),
    (dict(name="8", scan=72, is_keypad=True), "8"), (dict(name="A", scan=30), "a"),
    (dict(name="!", scan=2), "1"), (dict(name="print screen", scan=55), "printscreen"),
])
def test_key_names_do_not_depend_on_the_language(event, name):
    got = SimpleNamespace(event_type="down", scan_code=event["scan"], name=event["name"],
                          is_keypad=event.get("is_keypad", False))
    assert hotkeys_module.key_name(got) == name


def test_stop_key_stops_the_engine_before_the_screen_answers(make_app, keys):  # noqa: F811
    app = make_app()
    app.runner = MagicMock()
    keys("f8")
    assert app.runner.stop_all.called
    app.runner.reset_mock()
    app.recording, app.recorder = True, MagicMock()
    app.recorder.stop.return_value = []
    keys("f8")
    assert not app.runner.stop_all.called


def test_choosing_a_key_does_not_start_anything(make_app, keys):  # noqa: F811
    app = make_app()
    app.toggle_clicking = MagicMock()
    app.bind_hotkeys()
    heard = []
    app.listen_key(heard.append)
    keys("ctrl")
    keys("f6")
    QApplication.processEvents()
    assert heard == ["ctrl+f6"] and not app.toggle_clicking.called and len(keys.hooks) == 1


def test_leaving_settings_gives_up_choosing_a_key(make_window, keys):  # noqa: F811
    window = make_window()
    window.go(6)
    page = window.pages.current
    page.keys["hk_clk"].click()
    assert page.keys["hk_clk"].waiting
    window.go(0)
    tap(keys, "a")
    QApplication.processEvents()
    assert window.app.prefs.hk_clk == "f6" and not page.keys["hk_clk"].waiting


def test_a_key_can_be_removed_except_the_stop_key(make_window, keys):  # noqa: F811
    window = make_window()
    window.go(6)
    page = window.pages.current
    for name in ("hk_clk", "hk_key", "hk_stop"):
        page.keys[name].click()
        tap(keys, "delete")
        QApplication.processEvents()
    assert (window.app.prefs.hk_clk, window.app.prefs.hk_key, window.app.prefs.hk_stop) == ("", "", "f8")


def test_detecting_enter_does_not_confirm_the_panel(make_window, keys):  # noqa: F811
    window = make_window()
    sheet = dialogs.step_sheet(window, "key_press").open()
    sheet.form.put(key="a")
    button(sheet, "Detectar").click()
    keys("enter")
    QTest.keyClick(sheet, Qt.Key.Key_Return)
    QTest.keyClick(sheet.findChild(QLineEdit), "x")
    assert sheets(window) == [sheet] and sheet.form.values["key"] == "enter"


def test_closing_the_panel_gives_the_keys_back(make_window, keys):  # noqa: F811
    window = make_window()
    sheet = dialogs.step_sheet(window, "key_press").open()
    button(sheet, "Detectar").click()
    sheet.cancel()
    assert not window.app.listening
    window.app.toggle_clicking = MagicMock()
    window.app.bind_hotkeys()
    tap(keys, "f6")
    QApplication.processEvents()
    assert window.app.toggle_clicking.called


# ── começar pelo botão ─────────────────────────────────────────
def test_start_button_waits_for_the_mouse_to_leave(make_window, monkeypatch):  # noqa: F811
    window = make_window()
    app, page = window.app, window.pages.current
    app.runner = MagicMock()
    page.start.click()
    assert app.waiting and app.busy and not app.clicking and page.start.text() == "Cancelar"
    page.start.click()
    assert not app.busy and page.start.text() == "Começar"
    monkeypatch.setattr(type(app), "WAIT_S", 0)
    page.start.click()
    assert app.clicking and not app.waiting
    page.start.click()
    assert not app.clicking


def test_hotkey_or_fixed_point_starts_at_once(make_window):  # noqa: F811
    window = make_window()
    app = window.app
    app.runner = MagicMock()
    app.click_button()
    app.toggle_clicking()             # F6 durante a contagem
    assert app.clicking and not app.waiting
    app.stop_all()
    app.script.pos_mode = "fixed"
    app.click_button()
    assert app.clicking


def test_typing_without_delay_does_not_write_on_itself(make_window):  # noqa: F811
    app = make_window().app
    app.runner = MagicMock()
    app.script.type_text, app.script.type_delay = "oi", "0"
    app.type_button()
    assert app.waiting and not app.typing
    app.stop_all()
    app.script.type_delay = "3"
    app.type_button()
    assert app.typing and not app.waiting


# ── painéis ────────────────────────────────────────────────────
@pytest.mark.parametrize("search", ["", "nada parecido"])
def test_enter_without_a_choice_keeps_the_action_panel_open(make_window, search):  # noqa: F811
    window = make_window()
    window.go(2)
    window.pages.current.new_step()
    sheet = sheets(window)[0]
    sheet.search.setText(search)
    QTest.keyClick(sheet.search, Qt.Key.Key_Return)
    assert sheets(window) == [sheet]


def test_action_search_ignores_accents(make_window):  # noqa: F811
    window = make_window()
    chosen = []
    sheet = dialogs.ActionSheet(window).open(chosen.append)
    sheet.search.setText("mudar variavel")
    QTest.keyClick(sheet.search, Qt.Key.Key_Return)
    assert chosen == ["set_var"]


def test_enter_on_cancel_cancels(make_window):  # noqa: F811
    window = make_window()
    done = []
    sheet = dialogs.confirm(window, "Apagar?", "Tudo", "Apagar", lambda: done.append(1))
    QTest.keyClick(button(sheet, "Cancelar"), Qt.Key.Key_Return)
    assert not done and not sheets(window)


def test_panel_saves_even_if_the_list_behind_was_rebuilt(make_window):  # noqa: F811
    window = make_window()
    window.app.ntfy.set_monitors([Monitor(name="antes", trigger_type="event", event_name="macro_stopped")])
    window.app.phone_changed.emit()
    window.go(5)
    edit = next(b for b in window.pages.current.findChildren(Btn) if b.toolTip() == "Editar")
    edit.setFocus()
    edit.click()
    sheet = sheets(window)[0]
    window.app.phone_changed.emit()            # a conexão mudou: a lista é refeita
    wait_until(lambda: not hotkeys_valid(edit))
    sheet.form.put(name="depois")
    sheet.accept()
    assert [m.name for m in window.app.ntfy.get_monitors()] == ["depois"]


def hotkeys_valid(widget):
    from shiboken6 import isValid
    QApplication.sendPostedEvents(None, 52)    # DeferredDelete
    return isValid(widget)


def test_number_shortcuts_do_not_change_the_screen_behind_a_panel(make_window):  # noqa: F811
    window = make_window()
    sheet = dialogs.confirm(window, "Título", "Texto", "Ok", lambda: None)
    window._go_by_key(3)
    assert window.pages.index == 0
    sheet.cancel()
    window._go_by_key(3)
    assert window.pages.index == 3


def test_repeated_shortcut_keeps_what_was_typed(make_window):  # noqa: F811
    window = make_window()
    page = window.pages.pages[3]
    window.app.save_hotstrings([{"trigger": ":a:", "expand": "1"}, {"trigger": ":b:", "expand": "2"}])
    page._edit(1)
    sheet = sheets(window)[0]
    sheet.trigger.setText(":a:")
    sheet.accept()
    assert sheets(window) == [sheet] and "já tem" in sheet.error.text()
    sheet.trigger.setText(":c:")
    sheet.accept()
    assert [h["trigger"] for h in window.app.hotstrings.get_all()] == [":a:", ":c:"]


def test_removing_asks_first(make_window):  # noqa: F811
    window = make_window()
    app = window.app
    app.save_hotstrings([{"trigger": ":a:", "expand": "1"}])
    app.stops = [StopCondition(type="var", var_name="x")]
    window.pages.pages[3]._remove(0)
    window.pages.pages[2]._drop_stop(0)
    assert app.hotstrings.get_all() and app.stops
    for sheet in sheets(window):
        sheet.accept()
    assert not app.hotstrings.get_all() and not app.stops


def test_closed_panel_does_not_run_late_adjustments(make_window, capfd):  # noqa: F811
    window = make_window()
    sheet = dialogs.step_sheet(window, "wait").open()
    sheet.form.put(delay_ms=5)
    sheet.close_with(None)
    hotkeys_valid(sheet)
    QTest.qWait(20)
    assert "already deleted" not in capfd.readouterr().err


# ── campos ─────────────────────────────────────────────────────
@pytest.mark.parametrize("low, high, empty, typed, fixed", [
    (1, 100, False, "", "1"), (1, 100, False, "0", "1"), (-500, 500, False, "", "0"), (50, 100, False, "7", "50"),
    (-500, 500, True, "-", ""), (0, 9, False, "4", "4")])
def test_number_field_fixes_what_is_out_of_range(qt, low, high, empty, typed, fixed):  # noqa: F811
    field = NumField("5", low, high, allow_empty=empty)
    field.edit.setText(typed)
    QTest.keyClick(field.edit, Qt.Key.Key_Return)
    assert field.text() == fixed


# ── macro ──────────────────────────────────────────────────────
def test_if_comes_with_its_end(make_window):  # noqa: F811
    window = make_window()
    page = window.pages.pages[2]
    page._insert(MacroStep("if"))
    page._insert(MacroStep("wait"))
    app = window.app
    assert [s.action for s in app.steps] == ["if", "wait", "endif"]
    app.undo()
    app.undo()
    assert app.steps == []


def test_unpaired_blocks_are_pointed_out():
    steps = [MacroStep(a) for a in ("endif", "if", "if", "else", "endif")]
    assert block_problems(steps) == {0: "falta o “Se” antes", 1: "falta o “Fim do se”"}


def test_only_the_new_step_lights_up(make_window):  # noqa: F811
    window = make_window()
    app, steps = window.app, window.pages.pages[2].list
    for key in "abc":
        app.add_step(MacroStep("key_press", key=key))
    app.add_step(MacroStep("wait"), 1)
    assert list(steps._flashed) == [1]
    app.remove_step(0)
    app.undo()
    assert list(steps._flashed) == [0]


def test_steps_changing_during_a_drag_do_not_break_the_list(make_window):  # noqa: F811
    window = make_window()
    window.app.steps = [MacroStep("wait"), MacroStep("wait")]
    window.app.steps_changed.emit()
    window.go(2)
    steps = window.pages.current.list
    QTest.mousePress(steps, Qt.MouseButton.LeftButton, pos=QPoint(120, 80))
    QTest.mouseMove(steps, QPoint(120, 20))
    window.app.clear_steps()
    assert steps._drag == -1 and not steps.grab().isNull()


def test_random_wait_needs_a_maximum():
    assert problem("wait", MacroStep("wait", delay_ms_min=100))
    assert not problem("wait", MacroStep("wait", delay_ms_min=100, delay_ms_max=200))


def test_preview_shows_unknown_tokens_as_they_will_be_typed():
    assert preview("{enter}{nome}{Tab}", False) == "[Enter]\n{nome}[Tab]"


# ── perfis, agenda e janela ────────────────────────────────────
def test_new_profile_name_survives_a_restart(make_app):  # noqa: F811
    app = make_app()
    write_slot(app, 1, "a")
    app.slot_names[0] = "Pesca"
    app.rename_slot(1)
    assert json.loads(open(app.slot_path(1), encoding="utf-8").read())["script"]["macro_steps"]
    assert make_app().slot_names[0] == "Pesca"


def test_opening_a_profile_asks_before_replacing_a_text(make_window):  # noqa: F811
    window = make_window()
    app = window.app
    write_slot(app, 1, "a")
    app.script.type_text = "importante"
    window.pages.pages[6]._ask_load(1)
    assert app.script.type_text == "importante" and sheets(window)


def test_editing_a_paused_schedule_keeps_it_paused(make_window):  # noqa: F811
    window = make_window()
    app = window.app
    app.save_rule(ScheduleRule(name="x", enabled=False))
    window.pages.pages[4]._edit(app.scheduler.get_all()[0])
    sheets(window)[0].accept()
    assert app.scheduler.get_all()[0].enabled is False
    assert "vazio" in app.toasts[-1]


def test_maximized_window_comes_back_maximized(make_window):  # noqa: F811
    window = make_window()
    window.showMaximized()
    window.close() if window.tray.isSystemTrayAvailable() else window._save_look()
    window.setWindowState(window.windowState() | Qt.WindowState.WindowMinimized)
    window.bring_back()
    assert window.isMaximized() and not window.isMinimized()
    assert make_window().isMaximized()


def test_warnings_reach_the_tray_when_the_window_is_hidden(make_window):  # noqa: F811
    window = make_window()
    window.tray = MagicMock(hide=window.tray.hide)
    window.app.toast.emit("na tela", "warning")
    assert not window.tray.showMessage.called
    window.hide()
    window.app.toast.emit("Adicione um ponto", "warning")
    assert window.tray.showMessage.call_count == 1


def test_phone_drawing_is_never_cut(make_window):  # noqa: F811
    window = make_window()
    window.go(5)
    page = window.pages.current
    for width in (980, 1180, 1600):      # sem a fonte do app, os textos dos testes são mais largos
        window.resize(width, 700)
        QApplication.processEvents()
        phone = page.phone
        assert not phone.isVisible() or phone.mapTo(page.viewport(), QPoint(phone.width(), 0)).x() <= page.viewport().width()
    assert phone.isVisible()


def test_example_with_instructions_shows_them_all(make_window):  # noqa: F811
    window = make_window()
    window._use_example(next(t for t in TEMPLATES if t.id == "gpo_fishing_auto_tap"))
    assert window.pages.index == 2 and sheets(window)


def test_example_does_not_replace_a_text_without_asking(make_window):  # noqa: F811
    window = make_window()
    window.app.script.type_text = "importante"
    window._use_example(next(t for t in TEMPLATES if t.type == "autokey"))
    assert window.app.script.type_text == "importante"
    sheets(window)[0].accept()
    assert window.app.script.type_text != "importante"
