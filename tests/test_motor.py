"""Motor: macros, digitação, cliques e arquivos, além do que test_engine.py já cobre."""
import json
import time
from datetime import datetime

import pytest

from core import persistent_vars
from core.engine import SequentialRunner, TypeLoop
from core.files import read_json, write_json
from core.macro_schema import MacroScript, MacroStep, StopCondition, rep_settings, script_to_dict
from core.ntfy_client import Monitor, NtfyClient
from core.scheduler import SchedulerWorker, ScheduleRule
from tests.test_engine import click_loop, run_macro, wait_until


def finish(driver, steps, reps=1, **kwargs):
    """Executa o macro até o fim e devolve os avisos dados."""
    stopped, warnings = [], []
    run_macro(driver, steps, reps, on_stop=lambda: stopped.append(1), on_warning=warnings.append, **kwargs)
    assert wait_until(lambda: stopped)
    return warnings


def keys(driver):
    return [value for kind, value in driver.log if kind == "key"]


# ── digitação ──────────────────────────────────────────────────
def test_enter_inside_text_is_pressed(driver):
    finish(driver, [MacroStep("set_var", var_name="nome", var_value="Bia"),
                    MacroStep("type", text="{nome}{ENTER}{tab}{sumiu}")])
    assert driver.log == [("char", "B"), ("char", "i"), ("char", "a"), ("key", "enter"), ("key", "tab")]


def test_fast_typing_does_not_flood_the_screen_with_notices(driver):
    notices = []
    loop = TypeLoop(driver)
    loop.configure(text="a", interval_ms=0, rep_mode="infinite", rep_count=1, delay_s=0,
                   on_status=notices.append)
    loop.start()
    time.sleep(0.45)
    loop.stop()
    assert len(driver.log) > 50 and len(notices) <= 7


# ── teclas e botões segurados ──────────────────────────────────
def test_held_key_is_released_when_the_macro_ends(driver):
    finish(driver, [MacroStep("key_down", key="ctrl"), MacroStep("mouse_down")])
    assert driver.log[-2:] == [("perform_key_up", "ctrl"), ("perform_mouse_up", "left")]


def test_pause_releases_held_keys_and_resume_presses_them_again(driver):
    runner = run_macro(driver, [MacroStep("key_down", key="w"), MacroStep("wait", delay_ms=60_000)])
    assert wait_until(lambda: driver.log)
    runner.pause()
    assert wait_until(lambda: driver.log[-1] == ("perform_key_up", "w"))
    runner.resume()
    assert wait_until(lambda: driver.log[-1] == ("perform_key_down", "w"))
    runner.stop()


# ── imagens, textos e esperas ──────────────────────────────────
def test_repeat_works_when_clicking_an_image_or_text(driver):
    driver.find_image_on_screen = driver.find_text_on_screen = lambda *a, **k: (10, 10, 4, 4)
    finish(driver, [MacroStep("image_click", image_data="x", repeat=3),
                    MacroStep("click_text", text_to_find="ok", repeat=2)])
    assert driver.log == [("click", 12, 12)] * 5


def test_paused_search_does_not_click(driver):
    found = []
    driver.find_image_on_screen = lambda *a, **k: found[0] if found else None
    runner = run_macro(driver, [MacroStep("image_click", image_data="x", image_timeout_ms=5000)], 1)
    time.sleep(0.05)
    runner.pause()
    found.append((0, 0, 2, 2))
    time.sleep(0.4)
    assert not [entry for entry in driver.log if entry[0] == "click"]
    runner.resume()
    assert wait_until(lambda: ("click", 1, 1) in driver.log)


@pytest.mark.parametrize("step", [
    MacroStep("image_click", image_data="x", image_timeout_ms=60_000),
    MacroStep("wait_pixel", x=1, y=1, color_rgb=[9, 9, 9], color_tolerance=0, image_timeout_ms=60_000),
])
def test_stop_condition_interrupts_every_search(driver, step):
    color = [255, 255, 255]
    driver.get_pixel_color = lambda x, y: tuple(color)
    driver.find_image_on_screen = lambda *a, **k: None
    reasons = []
    run_macro(driver, [step], 1, on_stop_condition=reasons.append, stop_conditions=[
        StopCondition(type="pixel", x=1, y=1, color_rgb=[0, 0, 0], label="fim")])
    time.sleep(0.1)
    color[:] = [0, 0, 0]
    assert wait_until(lambda: reasons == ["fim"], 1.0)


def test_faster_macro_does_not_give_up_sooner(driver):
    driver.find_image_on_screen = lambda *a, **k: None
    begin = time.monotonic()
    finish(driver, [MacroStep("wait_image", image_data="x", image_timeout_ms=500)], speed=10.0)
    assert time.monotonic() - begin >= 0.5


def test_color_condition_follows_the_window(driver):
    looked = []
    driver.get_window_rect = lambda hwnd: (1000, 500, 200, 100)
    driver.get_pixel_color = lambda x, y: looked.append((x, y)) or (0, 0, 0)
    finish(driver, [MacroStep("if", cond_type="pixel", cond_op="match", x=1, y=1, rel_x=0.5, rel_y=0.5,
                              color_rgb=[0, 0, 0]), MacroStep("endif")], target_hwnd=9)
    assert looked == [(1100, 550)]


# ── pular passos e blocos "se" ─────────────────────────────────
JUMP = dict(x=1, y=1, color_rgb=[0, 0, 0])


@pytest.mark.parametrize("skip, pressed", [
    (0, ["a", "b", "fim"]), (1, ["b", "fim"]), (3, ["fim"]), (5, ["fim"]), (6, []),
])
def test_jumping_out_of_a_block_never_runs_both_sides(driver, skip, pressed):
    driver.get_pixel_color = lambda x, y: (0, 0, 0)
    finish(driver, [
        MacroStep("set_var", var_name="x", var_value="1"),
        MacroStep("if", var_name="x", cond_value="1"),
        MacroStep("pixel_check", skip_steps=skip, **JUMP),
        MacroStep("key_press", key="a"), MacroStep("key_press", key="b"),
        MacroStep("else"),
        MacroStep("key_press", key="c"),
        MacroStep("endif"),
        MacroStep("key_press", key="fim")])
    assert keys(driver) == pressed


def test_highlight_shows_the_step_that_is_running(driver):
    shown = []
    runner = SequentialRunner(driver)
    steps = [MacroStep("if", var_name="x", cond_value="1"), MacroStep("key_press", key="a"),
             MacroStep("endif"), MacroStep("wait", delay_ms=60_000)]
    runner.start(steps, 1, 1, shown.append, None)
    assert wait_until(lambda: 3 in shown)
    assert shown == [0, 3] or shown == [0, 2, 3]
    runner.stop()


# ── avisos de falhas silenciosas ───────────────────────────────
def test_missing_macro_is_reported_once(driver, profiles):
    warnings = finish(driver, [MacroStep("call_macro", call_target="2")], reps=5)
    assert warnings == ["O macro chamado não foi encontrado: o perfil 2."]


def test_missing_programs_are_reported(driver):
    driver.has_opencv = driver.has_tesseract = lambda: False
    driver.find_image_on_screen = driver.find_text_on_screen = lambda *a, **k: None
    warnings = finish(driver, [MacroStep("image_click", image_data="x", image_timeout_ms=0),
                               MacroStep("click_text", text_to_find="ok")], reps=3)
    assert len(warnings) == 2 and "OpenCV" in warnings[0] and "Tesseract" in warnings[1]


def test_clicks_stop_when_the_window_closes(driver):
    driver.window_exists = lambda hwnd: len(driver.log) < 3
    warnings, stops = [], []
    loop = click_loop(driver, 1, lambda: stops.append(1), target_hwnd=5, on_warning=warnings.append)
    loop.start()
    assert wait_until(lambda: stops)
    assert warnings == ["A janela escolhida foi fechada."] and len(driver.log) == 3


# ── ritmo ──────────────────────────────────────────────────────
def test_time_spent_clicking_is_not_added_to_the_interval(driver):
    driver.perform_click = lambda *a, **k: (driver.log.append(1), time.sleep(0.02))
    loop = click_loop(driver, 50)
    loop.start()
    time.sleep(1.02)
    loop.stop()
    assert 18 <= len(driver.log) <= 21      # antes: 14


def test_late_clicks_are_not_fired_in_a_burst(driver):
    times = []

    def click(*args, **kwargs):
        times.append(time.perf_counter())
        if len(times) == 1:
            time.sleep(0.4)      # o computador travou
    driver.perform_click = click
    loop = click_loop(driver, 40, rep_mode="count", rep_count=6)
    loop.start()
    assert wait_until(lambda: len(times) == 6)
    assert min(b - a for a, b in zip(times[1:], times[2:])) >= 0.019


# ── variáveis salvas ───────────────────────────────────────────
def test_fast_counter_does_not_wear_the_disk(driver, profiles, monkeypatch):
    writes = []
    save = persistent_vars.write_json
    monkeypatch.setattr(persistent_vars, "write_json", lambda *a: (writes.append(1), save(*a)))
    finish(driver, [MacroStep("set_var", var_name="$n", var_op="add", var_value="1")], reps=100)
    assert persistent_vars.load_all() == {"$n": 100}
    assert len(writes) <= 3


# ── sites ──────────────────────────────────────────────────────
@pytest.mark.parametrize("template, sent", [
    ('{"content": "{texto}"}', '{"content": "disse \\"oi\\"\\ne saiu"}'),
    ("aviso: {texto}", 'aviso: disse "oi"\ne saiu'),
    ('{"n": {n}, "dados": {json}}', '{"n": 5, "dados": {"a": "b"}}'),
])
def test_variables_do_not_break_the_json(driver, monkeypatch, template, sent):
    import requests
    bodies = []

    def request(method, url, data, **kwargs):
        bodies.append(data.decode())
        raise requests.ConnectionError
    monkeypatch.setattr(requests, "request", request)
    warnings = finish(driver, [
        MacroStep("set_var", var_name="texto", var_value='disse "oi"\ne saiu'),
        MacroStep("set_var", var_name="n", var_value="5"),
        MacroStep("set_var", var_name="json", var_value='{"a": "b"}'),
        MacroStep("http_request", http_url="http://x", http_body=template)])
    assert bodies == [sent]
    assert len(warnings) == 1 and "não respondeu" in warnings[0]


# ── arquivos ───────────────────────────────────────────────────
def test_busy_file_is_tried_again(tmp_path, monkeypatch):
    import core.files as files
    path, real, tries = tmp_path / "a.json", files.os.replace, []

    def replace(src, dst):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("em uso pelo antivírus")
        real(src, dst)
    monkeypatch.setattr(files.os, "replace", replace)
    write_json(str(path), {"a": 1})
    assert read_json(str(path)) == {"a": 1}


def test_damaged_schedule_keeps_the_good_rules_and_a_copy(tmp_path):
    path = tmp_path / "scheduler.json"
    path.write_text(json.dumps({"rules": [{"name": "boa", "weekdays": None}, "lixo"]}), encoding="utf-8")
    worker = SchedulerWorker()
    worker.load(str(path))
    assert [rule.name for rule in worker.get_all()] == ["boa"]
    worker.save(str(path))
    path.write_text("{", encoding="utf-8")
    worker.load(str(path))
    assert (tmp_path / "scheduler.json.corrompido").read_text(encoding="utf-8") == "{"


def test_schedule_fires_right_away_and_only_once(monkeypatch):
    monkeypatch.setattr("core.scheduler.time.sleep", lambda s: real_sleep(min(s, 0.02)))
    fired = []
    worker = SchedulerWorker()
    worker.on_fire = fired.append
    worker.add(ScheduleRule(time=datetime.now().strftime("%H:%M"), freq="daily"))
    worker.start()
    real_sleep(0.3)
    worker.stop()
    assert len(fired) in (0, 1) and (fired or datetime.now().second < 2)
    assert worker.CHECK_INTERVAL_S <= 1


real_sleep = time.sleep


@pytest.mark.parametrize("speed, expected", [("1,5", 1.5), ("2", 2.0), ("", 1.0), ("x", 1.0)])
def test_speed_accepts_a_comma(speed, expected):
    script = MacroScript(macro_speed=speed, macro_rep_mode="count", macro_rep_count="3.0")
    assert rep_settings(script) == (3, 1, expected)
    assert script_to_dict(script)["simultaneous"] is False


# ── celular ────────────────────────────────────────────────────
def test_turning_every_phone_command_off_is_remembered(driver, tmp_path):
    path = str(tmp_path / "ntfy.json")
    client = NtfyClient(driver)
    assert not client.chose_cmds
    client.set_allowed_cmds(set())
    client.save(path)
    again = NtfyClient(driver)
    again.load(path)
    assert again.chose_cmds and again.get_allowed_cmds() == set()


def test_alert_finds_its_window_again_after_restart(driver, tmp_path):
    path = str(tmp_path / "ntfy.json")
    client = NtfyClient(driver)
    client.set_monitors([Monitor(target_hwnd=5, target_win_name="Jogo")])
    client.save(path)
    client.load(path)
    driver.find_window = lambda hwnd, title: 77 if (hwnd, title) == (-1, "Jogo") else 0
    driver.get_window_rect = lambda hwnd: (hwnd, 0, 10, 10)
    monitor, = client.get_monitors()
    assert client._get_monitor_region(monitor) == (77, 0, 10, 10)
