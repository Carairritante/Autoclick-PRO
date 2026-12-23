"""Testes com a janela real. Pulados se não houver tkinter ou tela."""
import json
from unittest.mock import MagicMock

import pytest

tk = pytest.importorskip("tkinter")

from core.macro_schema import MacroStep, StopCondition
from core.scheduler import ScheduleRule


@pytest.fixture
def make_app(profiles, monkeypatch):
    try:
        tk.Tk().destroy()
    except tk.TclError:
        pytest.skip("sem tela disponível")
    import ui.app as app_module
    import ui.tabs.macro, ui.tabs.monitor, ui.tabs.scheduler, ui.tabs.settings  # noqa: E401,F401
    for module in (app_module, ui.tabs.monitor, ui.tabs.scheduler, ui.tabs.settings):
        for name in ("PROFILES_DIR", "SESSION_PATH", "SCHEDULER_PATH", "NTFY_CONFIG_PATH",
                     "HOTSTRINGS_PATH", "ONBOARDING_PATH"):
            if hasattr(module, name):
                import core.paths
                monkeypatch.setattr(module, name, getattr(core.paths, name))
    monkeypatch.setattr(app_module, "_ROOT", str(profiles))
    monkeypatch.setattr(app_module, "HAS_TRAY", False)
    monkeypatch.setattr(app_module, "WindowsDriver", MagicMock)
    monkeypatch.setattr(app_module.AutoClickPro, "_maybe_show_welcome", lambda self: None)
    opened = []

    def make():
        app = app_module.AutoClickPro()
        app._ntfy = MagicMock()
        opened.append(app)
        return app

    yield make
    for app in opened:
        try:
            app._quit_app()
        except tk.TclError:
            pass


def fake_runner(app, paused=False):
    runner = MagicMock(is_paused=paused, is_running=True)
    app._macro_runner = MagicMock()
    app._macro_runner.get_sequential_runner.return_value = runner
    return runner


def save_slot(app, slot, key, reps):
    app._macro_steps = [MacroStep("key_press", key=key)]
    app.var_macro_rep_mode.set("count")
    app.var_macro_rep_count.set(str(reps))
    app.var_slot_names[slot - 1].set("farm")
    app._save_slot(slot)


def test_everything_comes_back_after_closing(make_app):
    app = make_app()
    app._macro_steps = [MacroStep("type", text="olá")]
    app._stop_conditions = [StopCondition(type="var", var_name="n", var_value="3")]
    app.type_text.delete("1.0", "end")
    app.type_text.insert("1.0", "texto")
    app.var_interval_ms.set("321")
    app.var_macro_rep_mode.set("count")
    app.var_macro_rep_count.set("7")
    app.var_hk_clk.set("f2")
    app._quit_app()

    again = make_app()
    assert [s.text for s in again._macro_steps] == ["olá"]
    assert again._stop_conditions[0].var_name == "n"
    assert again.type_text.get("1.0", "end-1c") == "texto"
    assert again.var_interval_ms.get() == "321"
    assert (again.var_macro_rep_mode.get(), again.var_macro_rep_count.get()) == ("count", "7")
    assert again.var_hk_clk.get() == "f2"


def test_unreadable_session_is_kept_aside(make_app, profiles):
    (profiles / "session.json").write_text("{quebrado", encoding="utf-8")
    app = make_app()
    assert app._macro_steps == []
    assert (profiles / "session.json.corrompido").read_text(encoding="utf-8") == "{quebrado"


def test_hotkeys_from_old_slots_survive_the_update(make_app, profiles):
    (profiles / "slot1.json").write_text(json.dumps(
        {"version": 2, "slot_name": "farm", "script": {}, "ui": {"hk_clk": "f3"}}), encoding="utf-8")
    app = make_app()
    assert app.var_hk_clk.get() == "f3" and app.var_slot_names[0].get() == "farm"


def test_profile_keeps_repetitions_and_my_hotkeys(make_app):
    app = make_app()
    save_slot(app, 1, "a", 5)
    app.var_macro_rep_mode.set("infinite")
    app.var_hk_clk.set("f2")
    app._load_slot(1)
    assert (app.var_macro_rep_mode.get(), app.var_macro_rep_count.get()) == ("count", "5")
    assert app.var_hk_clk.get() == "f2"


def test_schedule_runs_slot_without_replacing_open_macro(make_app):
    app = make_app()
    save_slot(app, 1, "a", 5)
    app._macro_steps = [MacroStep("type", text="não salvo")]
    app.var_macro_rep_mode.set("infinite")
    runner = fake_runner(app)
    app._fire_schedule(ScheduleRule(name="r", macro_target="1"))
    sent = runner.start.call_args.kwargs
    assert [s.key for s in sent["steps"]] == ["a"] and sent["repeat_count"] == 5
    assert app._macro_steps[0].text == "não salvo"


def test_phone_run_by_name_keeps_open_macro(make_app):
    app = make_app()
    save_slot(app, 2, "b", 3)
    app._macro_steps = [MacroStep("type", text="não salvo")]
    runner = fake_runner(app)
    app._ntfy_handle_command("run", "farm")
    assert [s.key for s in runner.start.call_args.kwargs["steps"]] == ["b"]
    assert app._macro_steps[0].text == "não salvo"


@pytest.mark.parametrize("cmd,paused,called", [
    ("resume", False, None), ("resume", True, "resume"),
    ("pause", True, None), ("pause", False, "pause"),
])
def test_phone_pause_and_resume_never_toggle(make_app, cmd, paused, called):
    app = make_app()
    runner = fake_runner(app, paused)
    app._macro_running = True
    app._ntfy_handle_command(cmd)
    assert runner.pause.called == (called == "pause")
    assert runner.resume.called == (called == "resume")
    app._macro_running = False


def test_click_on_stop_button_is_not_recorded(make_app):
    app = make_app()
    app._nb.select(app.tab_macro)
    app.update()
    x, y = app.rec_btn.winfo_rootx() + 3, app.rec_btn.winfo_rooty() + 3
    app._recorder = MagicMock()
    app._recorder.stop.side_effect = lambda: [MacroStep("click", x=-9, y=-9), MacroStep("click", x=x, y=y)]
    app._macro_stop_recording(via_button=True)
    assert len(app._macro_steps) == 1
    app._macro_stop_recording(via_button=False)
    assert len(app._macro_steps) == 3


def test_form_template_runs_once(make_app):
    from ui.templates import TEMPLATES, apply_template
    app = make_app()
    apply_template(app, next(t for t in TEMPLATES if t.id == "form_tab_type"))
    assert (app.var_macro_rep_mode.get(), app.var_macro_rep_count.get()) == ("count", "1")
