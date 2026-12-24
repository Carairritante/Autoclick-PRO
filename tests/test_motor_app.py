"""Ligação do motor com o app: o que é lembrado, avisado e recusado."""
import json
import time

from core.macro_schema import MacroStep, UIProfile
from core.ntfy_client import NtfyClient
from studio.controller import number
from tests.test_studio import make_app, qt  # noqa: F401


def pump(qt, until, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not until():
        qt.processEvents()
        time.sleep(0.005)
    return until()


def test_what_was_on_comes_back_on(make_app, monkeypatch):
    monkeypatch.setattr(NtfyClient, "start", lambda self: setattr(self, "_running", True))
    app = make_app()
    app.set_hotstrings_on(True)
    app.set_phone_on(True)
    app.simultaneous, app.record_keyboard = True, False
    app.shutdown()
    again = make_app()
    assert again.hotstrings.is_running and again.ntfy.is_running
    assert again.simultaneous and not again.record_keyboard
    again.set_phone_on(False)
    again.set_hotstrings_on(False)
    again.shutdown()
    last = make_app()
    assert not last.hotstrings.is_running and not last.ntfy.is_running


def test_phone_commands_turned_off_stay_off(make_app):
    app = make_app()
    assert "stop" in app.ntfy.get_allowed_cmds()       # primeira vez: os comandos básicos
    app.ntfy.set_allowed_cmds(set())
    app.save_phone()
    app.shutdown()
    assert make_app().ntfy.get_allowed_cmds() == set()


def test_decimal_interval_is_not_turbo(make_app):
    app = make_app()
    app.script.interval_s, app.script.interval_ms = "1,5", "0"
    assert app.interval_ms() == 1500
    assert number("2.9") == 2 and number("x", default=7) == 7 and number("inf", default=7) == 7


def test_closed_window_is_refused_and_a_reopened_one_is_used(make_app):
    app = make_app()
    app.set_target(5, "Jogo")
    app.driver.find_window = lambda hwnd, title: 0
    app.start_clicking()
    assert not app.clicking and "não está aberta" in app.toasts[-1]
    app.driver.find_window = lambda hwnd, title: 9
    app.start_clicking()
    assert app.clicking and app.target_hwnd == 9


def test_nothing_starts_during_a_recording(make_app):
    app = make_app()
    app.script.type_text = "a"
    app.recording = True
    app.start_clicking()
    app.start_typing()
    assert not app.clicking and not app.typing
    app.recording = False


def test_fast_macro_does_not_flood_the_screen(make_app, qt):
    app = make_app()
    app.steps = [MacroStep("set_var", var_name="n", var_op="add", var_value="1")] * 50
    app.script.macro_rep_mode, app.script.macro_rep_count = "count", "20"
    posted, deliver = [], app.post
    app.post = lambda fn: (posted.append(1), deliver(fn))
    app.start_macro()
    time.sleep(0.5)                        # interface ocupada enquanto o macro roda
    waiting = len(posted)
    assert pump(qt, lambda: not app.macro_running)
    assert waiting <= 5                    # antes: 2000
    assert app.variables["n"] == "1000"


def test_undo_brings_back_the_macro_replaced_by_a_file(make_app, tmp_path):
    app = make_app()
    app.steps = [MacroStep("key_press", key="a")]
    other = tmp_path / "outro.json"
    other.write_text("\ufeff" + json.dumps({"macro_steps": [{"action": "wait"}]}), encoding="utf-8")
    assert app.load_file(str(other)) and app.steps[0].action == "wait"
    app.undo()
    assert app.steps[0].key == "a"


def test_old_session_without_the_new_fields_opens():
    assert UIProfile().record_keyboard and not UIProfile().phone_on
