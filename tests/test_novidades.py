"""Conferir o macro, esconder o app, clicar segurando a tecla e atualizar. Pulados se não houver PySide6."""
import hashlib
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core import paths, updates
from core.downloads import RELEASES, DownloadError
from core.engine import SequentialRunner
from core.macro_schema import MacroStep, StopCondition
from core.version import VERSION
from studio.dialogs import ReviewSheet
from studio.review import review
from studio.widgets import Sheet
from tests.test_interface import button, keys, tap  # noqa: F401
from tests.test_studio import fake_runner, make_app, make_window, qt, wait_until, write_slot  # noqa: F401


def texts(app):
    return [issue.text for issue in review(app)]


# ── conferir antes de executar ─────────────────────────────────
def test_a_good_macro_has_no_issues(make_app):  # noqa: F811
    app = make_app()
    write_slot(app, 1, "a")
    app.steps = [MacroStep("click", x=1, y=2), MacroStep("key_press", key="ctrl+c"), MacroStep("call_macro"),
                 MacroStep("type", text="olá {ENTER}"), MacroStep("click_text", text_to_find="ok"), MacroStep("note")]
    assert texts(app) == []


def test_review_finds_what_is_missing(make_app):  # noqa: F811
    app = make_app()
    app.driver.has_tesseract = lambda: False
    app.steps = [MacroStep("image_click"), MacroStep("if", var_name="x"), MacroStep("call_macro", call_target="2"),
                 MacroStep("open_target", target_id="sumiu"), MacroStep("click_text", text_to_find="ok")]
    app.stops = [StopCondition(label="Fim"), StopCondition(enabled=False)]
    found = texts(app)
    for part in ("Passo 1: falta escolher a imagem.", "Passo 2: falta o “Fim do se”.",
                 "Passo 3: o perfil 2 está vazio.", "Passo 4: o destino foi removido.",
                 "Parar sozinho, “Fim”: falta escolher a imagem.", "Falta instalar a leitura de tela (o Tesseract)."):
        assert part in found
    assert len(found) == 6


@pytest.mark.parametrize("step, clash", [
    (MacroStep("key_press", key="f8"), True), (MacroStep("key_down", key="F8"), True),
    (MacroStep("key_press", key="ctrl+f8"), True),      # Parar tudo vale com qualquer modificador
    (MacroStep("type", text="oi{F8}"), True), (MacroStep("key_press", key="shift+f6"), True),
    (MacroStep("key_press", key="ctrl+f6"), False), (MacroStep("key_up", key="f8"), False),
    (MacroStep("key_press", key="f5"), False)])
def test_review_finds_steps_that_press_the_app_keys(make_app, step, clash):  # noqa: F811
    app = make_app()
    app.steps = [step]
    assert bool(texts(app)) == clash


def test_review_finds_two_functions_on_the_same_key(make_app):  # noqa: F811
    app = make_app()
    app.steps = [MacroStep("wait", delay_ms=1)]
    app.prefs.hk_rec = app.prefs.hk_macro = "f9"
    assert texts(app) == ["A tecla F9 serve para “Executar o macro” e para “Gravar o macro”."]


def test_issues_are_shown_before_running_and_can_be_accepted(make_window):  # noqa: F811
    window = make_window()
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    app, runner = window.app, fake_runner(window.app)
    app.steps = [MacroStep("image_click")]
    app.toggle_macro()
    app.toggle_macro()
    (sheet,) = window.findChildren(ReviewSheet)          # apertar de novo não empilha outro painel
    assert not runner.start.called
    button(sheet, "Executar mesmo assim").click()
    assert runner.start.call_count == 1
    app.stop_macro()
    app.toggle_macro()                                   # já aceito: não pergunta de novo
    assert runner.start.call_count == 2


def test_issues_do_not_block_when_the_app_is_not_in_front(make_window, monkeypatch):  # noqa: F811
    window = make_window()
    monkeypatch.setattr(window, "isActiveWindow", lambda: False)
    runner = fake_runner(window.app)
    window.app.steps = [MacroStep("image_click")]
    window.app.toggle_macro()
    assert runner.start.called and window.app.toasts == ["Passo 1: falta escolher a imagem."]


def test_closed_window_is_reported_first(make_window):  # noqa: F811
    window = make_window()
    app, runner = window.app, fake_runner(window.app)
    app.steps = [MacroStep("image_click")]
    app.set_target(5, "Jogo")
    app.driver.find_window = lambda hwnd, title: 0
    app.toggle_macro()
    assert app.toasts == ["A janela “Jogo” não está aberta."]
    assert not runner.start.called and not window.findChildren(ReviewSheet)


# ── esconder durante o macro ───────────────────────────────────
def test_window_hides_during_the_macro_and_comes_back(make_window, monkeypatch):  # noqa: F811
    window = make_window()
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    app = window.app
    monkeypatch.setattr(type(app), "MAKE_WAY_S", .3)
    app.steps = [MacroStep("key_press", key="a")]
    app.script.macro_rep_mode = "count"
    app.toggle_macro()
    assert window.isMinimized() and app.macro_running
    QTest.qWait(100)
    assert ("key", "a") not in app.driver.log            # espera a janela sair da frente
    wait_until(lambda: not app.macro_running)
    assert ("key", "a") in app.driver.log and not window.isMinimized()


def test_window_stays_when_it_should(make_window, monkeypatch):  # noqa: F811
    window = make_window()
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    app, runner = window.app, fake_runner(window.app)
    app.steps = [MacroStep("wait", delay_ms=1)]

    def runs_without_hiding():
        app.toggle_macro()
        stayed = not window.isMinimized() and runner.start.call_args.kwargs["start_delay_s"] == 0
        app.stop_macro()
        return stayed

    app.step_by_step = True                              # precisa do botão Próximo passo
    assert runs_without_hiding()
    app.step_by_step, app.prefs.hide_on_run = False, False
    assert runs_without_hiding()
    app.prefs.hide_on_run = True
    monkeypatch.setattr(window, "isActiveWindow", lambda: False)
    assert runs_without_hiding()


def test_stop_during_the_start_delay_runs_nothing(driver):
    runner = SequentialRunner(driver)
    runner.start([MacroStep("key_press", key="a")], 1, 1, None, None, start_delay_s=.2)
    runner.stop()
    runner._thread.join(2)
    assert not runner._thread.is_alive() and driver.log == []


# ── clicar enquanto segura ─────────────────────────────────────
def test_clicks_only_while_the_key_is_held(make_app, keys):  # noqa: F811
    app = make_app()
    app.script.rep_mode = "hold"
    app.set_interval(5)
    keys("f6")
    wait_until(lambda: app.clicking and app.clicks > 2)
    keys("f6")                                           # repetição automática da tecla
    keys("w")
    keys("w", "up")
    QApplication.processEvents()
    assert app.clicking
    keys("f6", "up")
    assert not app.runner.get_click_loop().is_running    # para na hora, sem esperar a tela
    QApplication.processEvents()
    assert not app.clicking


def test_a_quick_tap_in_hold_mode_does_not_get_stuck(make_app, keys):  # noqa: F811
    app = make_app()
    app.script.rep_mode = "hold"
    tap(keys, "f6")                                      # soltou antes de a tela tratar o aperto
    QTest.qWait(30)
    assert not app.clicking and not app.runner.get_click_loop().is_running


def test_changing_keys_while_holding_stops_the_clicks(make_app, keys):  # noqa: F811
    app = make_app()
    app.script.rep_mode = "hold"
    keys("f6")
    QApplication.processEvents()
    assert app.clicking
    app.set_hotkey("hk_clk", "f3")
    QApplication.processEvents()
    assert not app.clicking


def test_the_key_still_toggles_in_the_other_modes(make_app, keys):  # noqa: F811
    app = make_app()
    tap(keys, "f6")
    QApplication.processEvents()
    assert app.clicking
    tap(keys, "f6")
    QApplication.processEvents()
    assert not app.clicking


def test_start_button_explains_the_hold_mode(make_window):  # noqa: F811
    window = make_window()
    page = window.pages.current
    page._pick_until("hold")
    assert page.start.text() == "Segure a tecla" and "F6" in page.hold_note.text()
    page.start.click()
    assert not window.app.busy and "Segure F6" in window.app.toasts[-1]


# ── atualizar ──────────────────────────────────────────────────
SETUP = b"instalador" * 1000


def answer(tag="v99.0.0", digest=None, name=updates.SETUP, url=RELEASES + "v99.0.0/x.exe"):
    digest = digest or "sha256:" + hashlib.sha256(SETUP).hexdigest()
    return {"tag_name": tag, "html_url": "https://exemplo", "assets": [
        {"name": name, "digest": digest, "size": len(SETUP), "browser_download_url": url}]}


@pytest.fixture
def github(profiles, monkeypatch):
    """GitHub falso: `github.data` é a resposta e `github.body`, o arquivo baixado."""
    fake = SimpleNamespace(data=answer(), body=SETUP)

    def get(url, **_options):
        reply = MagicMock()
        reply.__enter__.return_value = reply
        reply.json.return_value = fake.data
        reply.iter_content.side_effect = lambda size: (fake.body[i:i + 1000] for i in range(0, len(fake.body), 1000))
        if fake.data is None:
            raise updates.requests.ConnectionError
        return reply

    monkeypatch.setattr(updates.requests, "get", get)
    monkeypatch.setattr(paths, "PROFILES_DIR", str(profiles / "profiles"))
    return fake


def test_only_a_newer_and_complete_release_counts(github):
    assert updates.latest().version == "99.0.0"
    for data in (answer(tag=f"v{VERSION}"), answer(tag="v1.99.9"), answer(tag="teste"), answer(digest="md5:1"),
                 answer(name="outro.exe"), answer(url="https://outro.site/x.exe")):
        github.data = data
        assert updates.latest() is None
    github.data = None
    with pytest.raises(DownloadError):
        updates.latest()


def test_versions_compare_as_numbers():
    assert updates._numbers("2.10.0") > updates._numbers("2.9.0")


def test_a_damaged_download_is_thrown_away(github):
    release, seen = updates.latest(), []
    path = updates.download(release, seen.append)
    with open(path, "rb") as f:
        assert f.read() == SETUP
    assert seen[-1] == 100 and seen == sorted(set(seen))
    github.body = SETUP[:-1] + b"x"
    with pytest.raises(DownloadError):
        updates.download(release, seen.append)
    assert not os.path.exists(path)


def test_update_button_downloads_installs_and_closes(make_window, github, monkeypatch):  # noqa: F811
    window = make_window()
    app, opened, notes = window.app, [], []
    monkeypatch.setattr(paths, "INSTALLED", True)
    monkeypatch.setattr(updates.subprocess, "Popen", lambda command, **options: opened.append((command, options)))
    monkeypatch.setattr(window, "quit", lambda: None)
    closed = []
    app.update_started.connect(lambda: closed.append(True))
    app.tray_note.connect(lambda _text, title: notes.append(title))
    assert not window.update_button.isVisible()
    app.look_for_updates()
    wait_until(window.update_button.isVisible)
    app.look_for_updates()
    QTest.qWait(50)
    assert len(notes) == 1                               # avisa uma vez por versão
    window.update_button.click()
    window.findChildren(Sheet)[0].accept()
    wait_until(lambda: closed)
    (command, options), = opened
    assert command[1:] == updates.SETUP_ARGS and options["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_failed_update_can_be_tried_again(make_window, github):  # noqa: F811
    window = make_window()
    app = window.app
    app._found_release(updates.latest(), asked=False)
    github.body = b"quebrado"
    app.install_update()
    wait_until(lambda: app.update_progress is None)
    assert "defeito" in app.toasts[-1] and window.update_button.isEnabled()


def test_searching_can_be_turned_off_but_still_works_when_asked(make_app, github):  # noqa: F811
    app = make_app()
    app.prefs.check_updates = False
    app.look_for_updates()
    QTest.qWait(50)
    assert app.release is None
    github.data = answer(tag=f"v{VERSION}")
    app.look_for_updates(asked=True)
    wait_until(lambda: app.toasts)
    assert "mais nova" in app.toasts[-1]
