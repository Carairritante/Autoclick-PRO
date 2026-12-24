import json
import time

import pytest

from core.engine import ClickLoop, SequentialRunner, TypeLoop, _number_from_ocr
from core.macro_schema import MacroScript, MacroStep, StopCondition, script_to_dict


def wait_until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def click_loop(driver, interval_ms, on_stop=None, **extra):
    loop = ClickLoop(driver)
    cfg = dict(interval_ms=interval_ms, button="left", double=False, burst=1,
               pos_mode="cursor", pos_x=0, pos_y=0, seq_positions=[],
               humanize=False, humanize_pct=0, jitter=False, jitter_px=0,
               rep_mode="infinite", rep_count=1, sound_enabled=False, on_stop=on_stop)
    loop.configure(**{**cfg, **extra})
    return loop


def run_macro(driver, steps, reps=None, **kwargs):
    runner = SequentialRunner(driver)
    kwargs.setdefault("on_stop", None)
    runner.start(steps, reps, 1, None, **kwargs)
    return runner


def test_restarting_quickly_keeps_a_single_click_loop(driver):
    loop = click_loop(driver, 200)
    loop.start()
    for _ in range(4):
        time.sleep(0.02)
        loop.stop()
        loop.start()
    driver.log.clear()
    time.sleep(1.1)
    loop.stop()
    assert 4 <= len(driver.log) <= 6


def test_restarting_quickly_keeps_a_single_macro(driver):
    steps = [MacroStep("key_press", key="a", delay_ms=200)]
    runner = run_macro(driver, steps)
    for _ in range(4):
        time.sleep(0.02)
        runner.stop()
        runner.start(steps, None, 1, None, None)
    time.sleep(1.1)
    runner.stop()
    assert 4 <= len(driver.log) <= 6


def test_old_run_does_not_stop_the_new_one(driver):
    stops = []
    runner = run_macro(driver, [MacroStep("wait", delay_ms=200)], on_stop=lambda: stops.append(1))
    runner.stop()
    runner.start([MacroStep("wait", delay_ms=5000)], None, 1, None, lambda: stops.append(2))
    time.sleep(0.4)
    assert stops == [] and runner.is_running
    runner.stop()


def test_turbo_speed_is_not_throttled(driver):
    loop = click_loop(driver, 1)
    loop.start()
    time.sleep(0.5)
    loop.stop()
    assert len(driver.log) > 150


@pytest.mark.parametrize("make", [
    lambda d, stop: click_loop(d, 60_000, stop),
    lambda d, stop: _typing(d, stop),
])
def test_corner_stops_simple_loops_during_a_long_wait(driver, make):
    stops = []
    loop = make(driver, lambda: stops.append(1))
    loop.start()
    time.sleep(0.1)
    driver.pos = (0, 0)
    assert wait_until(lambda: stops == [1], 1.0)
    assert not loop.is_running


def _typing(driver, on_stop):
    loop = TypeLoop(driver)
    loop.configure(text="a", interval_ms=60_000, rep_mode="infinite", rep_count=1,
                   delay_s=0, on_stop=on_stop)
    return loop


def test_corner_stops_macro_during_a_long_wait(driver):
    stops, reasons = [], []
    runner = run_macro(driver, [MacroStep("wait", delay_ms=60_000)],
                       on_stop=lambda: stops.append(1), on_stop_condition=reasons.append)
    time.sleep(0.1)
    driver.pos = (0, 0)
    assert wait_until(lambda: stops == [1], 1.0)
    assert len(reasons) == 1 and "emergência" in reasons[0]
    assert not runner.is_running


def test_macro_finishes_and_notifies_once(driver):
    stops = []
    runner = run_macro(driver, [MacroStep("key_press", key="a")], 3, on_stop=lambda: stops.append(1))
    assert wait_until(lambda: stops)
    time.sleep(0.05)
    assert stops == [1] and len(driver.log) == 3 and not runner.is_running


def test_stop_releases_held_key_and_button(driver):
    runner = run_macro(driver, [MacroStep("key_down", key="w"), MacroStep("mouse_down", button="right"),
                                MacroStep("wait", delay_ms=60_000)])
    assert wait_until(lambda: len(driver.log) == 2)
    runner.stop()
    assert wait_until(lambda: len(driver.log) == 4, 1.0)
    assert driver.log[2:] == [("perform_key_up", "w"), ("perform_mouse_up", "right")]


def test_stop_interrupts_image_search(driver):
    driver.find_image_on_screen = lambda *a, **k: None
    runner = run_macro(driver, [MacroStep("image_click", image_data="x", image_timeout_ms=60_000)])
    time.sleep(0.05)
    thread = runner._thread
    runner.stop()
    thread.join(1.0)
    assert not thread.is_alive()


@pytest.mark.parametrize("text, stored", [
    ("5", 5), ("-2", -2), ("1.5", 1.5),
    ("00123", "00123"),                              # CEP, código com zeros
    ("12345678901234567890", 12345678901234567890),  # inteiro longo, sem arredondar
    ("nan", "nan"),
])
def test_variable_keeps_what_was_typed(driver, text, stored):
    values = []
    run_macro(driver, [MacroStep("set_var", var_name="x", var_value=text)], 1,
              on_variable_change=lambda name, value: values.append(value))
    assert wait_until(lambda: values)
    assert values == [stored] and type(values[0]) is type(stored)


@pytest.mark.parametrize("text, number", [
    ("Ouro: 1,234", 1234), ("1.234.567", 1234567), ("1.234,56", 1234.56), ("1,234.56", 1234.56),
    ("12,5%", 12.5), ("0.125", 0.125), ("-7", -7), ("nada", 0),
])
def test_number_read_from_the_screen(text, number):
    assert _number_from_ocr(text) == number


def test_saved_variable_works_inside_text(driver, profiles):
    stopped = []
    run_macro(driver, [MacroStep("set_var", var_name="$n", var_value="7"),
                       MacroStep("type", text="{$n}")], 1, on_stop=lambda: stopped.append(1))
    assert wait_until(lambda: stopped)
    assert ("char", "7") in driver.log


def test_click_at_cursor_works_with_a_target_window(driver):
    stopped = []
    run_macro(driver, [MacroStep("click")], 1, target_hwnd=99, on_stop=lambda: stopped.append(1))
    assert wait_until(lambda: stopped)
    assert driver.log[0][:4] == ("perform_click_to_hwnd", 99, 500, 500)


def test_error_in_an_action_is_reported(driver):
    def fail(*args):
        raise RuntimeError("tecla desconhecida")
    driver.perform_type = fail
    reasons, stopped = [], []
    run_macro(driver, [MacroStep("key_press", key="a")], 1, on_stop_condition=reasons.append,
              on_stop=lambda: stopped.append(1))
    assert wait_until(lambda: stopped)
    assert reasons == ["erro na ação 1 (key_press): tecla desconhecida"]


BLACK = StopCondition(type="pixel", x=1, y=1, color_rgb=[0, 0, 0], label="fim de jogo")


@pytest.mark.parametrize("steps", [
    [MacroStep("wait", delay_ms=60000)],
    [MacroStep("wait_image", image_data="x", image_timeout_ms=60000)],
])
def test_stop_condition_interrupts_a_long_wait(driver, steps):
    color = [255, 255, 255]
    driver.get_pixel_color = lambda x, y: tuple(color)
    driver.find_image_on_screen = lambda *a, **k: None
    reasons = []
    run_macro(driver, steps, 1, stop_conditions=[BLACK], on_stop_condition=reasons.append)
    time.sleep(0.2)
    assert reasons == []
    color[:] = [0, 0, 0]
    assert wait_until(lambda: reasons == ["fim de jogo"], 1.0)


def test_stop_condition_works_inside_a_called_macro(driver, monkeypatch, tmp_path):
    called = tmp_path / "chamado.json"
    script = MacroScript(macro_steps=[MacroStep("key_press", key="a", delay_ms=5)] * 40)
    called.write_text(json.dumps(script_to_dict(script)), encoding="utf-8")
    driver.get_pixel_color = lambda x, y: (0, 0, 0) if len(driver.log) >= 3 else (255, 255, 255)
    monkeypatch.setattr(SequentialRunner, "_resolve_macro_target", lambda *a: str(called))
    stopped = []
    run_macro(driver, [MacroStep("call_macro", call_target="1")], 1, stop_conditions=[BLACK],
              on_stop=lambda: stopped.append(1))
    assert wait_until(lambda: stopped)
    assert driver.log == [("key", "a")] * 3


def test_pause_does_not_consume_the_wait(driver):
    stopped = []
    runner = run_macro(driver, [MacroStep("wait", delay_ms=300)], 1,
                       on_stop=lambda: stopped.append(1))
    time.sleep(0.05)
    runner.pause()
    time.sleep(0.6)
    begin = time.monotonic()
    runner.resume()
    assert wait_until(lambda: stopped)
    assert time.monotonic() - begin > 0.1


def test_paste_mode_respects_the_interval_and_returns_the_clipboard(driver):
    clipboard = ["meu texto"]
    driver.save_clipboard = lambda: clipboard[0]
    driver.restore_clipboard = lambda text: clipboard.__setitem__(0, text)
    driver.set_clipboard_text = lambda text: clipboard.__setitem__(0, text) or True
    loop = TypeLoop(driver)
    loop.configure(text="oi", interval_ms=400, rep_mode="infinite", rep_count=1, delay_s=0,
                   paste_mode=True)
    loop.start()
    time.sleep(1.0)
    loop.stop()
    assert 1 <= driver.log.count(("key", "ctrl+v")) <= 3
    assert wait_until(lambda: clipboard == ["meu texto"])


def test_click_counter_starts_over_on_each_run(driver):
    loop = click_loop(driver, 1, rep_mode="count", rep_count=5)
    for _ in range(2):
        loop.start()
        assert wait_until(lambda: loop.clicks == 5)
        time.sleep(0.05)
        assert loop.clicks == 5
