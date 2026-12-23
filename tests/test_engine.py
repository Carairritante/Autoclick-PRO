import time

import pytest

from core.engine import ClickLoop, SequentialRunner, TypeLoop
from core.macro_schema import MacroStep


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
