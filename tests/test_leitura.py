"""Leitura de tela opcional: só carrega quando usada, e o app oferece o download quando um macro precisa."""
import hashlib
import io
import json
import os
import subprocess
import sys
import zipfile
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core import downloads, screen_reader
from core.downloads import DownloadError
from core.macro_schema import MacroStep, StopCondition

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def packed() -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_LZMA) as package:
        package.writestr("cv2/__init__.py", "")
        package.writestr("tesseract/tesseract.exe", "x")
    return data.getvalue()


@pytest.fixture
def github(tmp_path, monkeypatch):
    """Leitura de tela ainda não instalada, e um GitHub falso que entrega `github.body`."""
    body = packed()
    fake = SimpleNamespace(body=body, urls=[])

    def get(url, **_options):
        fake.urls.append(url)
        if fake.body is None:
            raise downloads.requests.ConnectionError
        reply = MagicMock()
        reply.__enter__.return_value = reply
        reply.iter_content.side_effect = lambda size: (fake.body[i:i + 100] for i in range(0, len(fake.body), 100))
        return reply

    info = tmp_path / "leitura.json"
    info.write_text(json.dumps({"sha256": hashlib.sha256(body).hexdigest(), "size": len(body)}))
    monkeypatch.setattr(downloads.requests, "get", get)
    monkeypatch.setattr(screen_reader, "INFO_PATH", str(info))
    monkeypatch.setattr(screen_reader, "FOLDER", str(tmp_path / "leitura"))
    return fake


def test_opening_the_app_loads_nothing():
    code = ("import sys; sys.path.insert(0, '.'); import tests.conftest as c; sys.modules.pop('pytesseract');"
            "import core.driver, core.engine; d = core.driver.WindowsDriver(); d.has_opencv(); d.has_tesseract();"
            "sys.exit('cv2' in sys.modules or 'pytesseract' in sys.modules)")
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0


def test_download_installs_everything_at_once(github, tmp_path):
    os.makedirs(tmp_path / "leitura.novo" / "resto")            # de uma tentativa interrompida
    seen = []
    screen_reader.download(seen.append)
    assert sorted(os.listdir(screen_reader.FOLDER)) == ["cv2", "tesseract"]
    assert not os.path.exists(tmp_path / "leitura.novo") and seen[-1] == 100
    assert screen_reader.reads_text() and github.urls[0].endswith(f"v{screen_reader.VERSION}/{screen_reader.PACKAGE}")


@pytest.mark.parametrize("body", [None, b"quebrado"])
def test_failed_download_leaves_nothing_behind(github, body):
    github.body = body
    with pytest.raises(DownloadError):
        screen_reader.download(lambda _percent: None)
    assert not os.path.exists(screen_reader.FOLDER)


def test_nothing_to_download_when_running_from_python(tmp_path, monkeypatch):
    monkeypatch.setattr(screen_reader, "INFO_PATH", str(tmp_path / "nada.json"))
    assert screen_reader.package() is None


# ── interface ──────────────────────────────────────────────────
pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from core.ntfy_client import Monitor  # noqa: E402
from studio.dialogs import ReaderSheet, ReviewSheet  # noqa: E402
from studio.review import screen_uses  # noqa: E402
from tests.test_interface import button  # noqa: E402
from tests.test_studio import fake_runner, make_app, make_window, qt, wait_until, write_slot  # noqa: E402, F401


@pytest.fixture
def window(make_window, github):  # noqa: F811
    window = make_window()
    ready = lambda: os.path.isdir(screen_reader.FOLDER)  # noqa: E731
    window.app.driver.has_opencv = window.app.driver.has_tesseract = ready
    return window


def test_uses_include_stop_conditions_and_called_macros(make_app):  # noqa: F811
    app = make_app()
    assert screen_uses(app, [MacroStep("click", x=1, y=1), MacroStep("if", cond_type="var")], []) == set()
    assert screen_uses(app, [], [StopCondition(type="image")]) == {"image"}
    assert screen_uses(app, [], [StopCondition(type="image", enabled=False)]) == set()
    write_slot(app, 1, "a")
    path = app.slot_path(1)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data["script"]["macro_steps"] = [{"action": "ocr_read"}, {"action": "call_macro", "call_target": "1"}]     # chama a si mesmo
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    assert screen_uses(app, [MacroStep("call_macro", call_target="1")], []) == {"text"}


def test_macro_that_reads_the_screen_offers_the_download_and_then_runs(window):
    app, runner = window.app, fake_runner(window.app)
    app.steps = [MacroStep("click_text", text_to_find="ok")]
    app.toggle_macro()
    app.toggle_macro()
    (sheet,) = window.findChildren(ReaderSheet)
    assert not runner.start.called
    button(sheet, "Baixar").click()
    wait_until(app.reader_ready)
    wait_until(lambda: app.reader_progress is None)
    assert not runner.start.called                          # baixar demora: quem começa é a pessoa
    button(sheet, "Executar o macro").click()
    assert runner.start.call_count == 1


def test_macro_can_run_without_the_download(window):
    app, runner = window.app, fake_runner(window.app)
    app.steps = [MacroStep("click_text", text_to_find="ok")]
    app.toggle_macro()
    button(window.findChildren(ReaderSheet)[0], "Executar sem baixar").click()
    assert runner.start.call_count == 1 and not app.reader_ready()
    app.stop_macro()
    app.toggle_macro()                                      # já respondeu: não pergunta de novo
    assert runner.start.call_count == 2


def test_other_macros_are_never_asked(window):
    app, runner = window.app, fake_runner(window.app)
    app.steps = [MacroStep("click", x=1, y=2)]
    app.toggle_macro()
    assert runner.start.called and not window.findChildren(ReaderSheet) and not window.findChildren(ReviewSheet)


def test_failed_download_can_be_tried_again(window, github):
    body, github.body = github.body, None
    window.offer_reader()
    (sheet,) = window.findChildren(ReaderSheet)
    button(sheet, "Baixar").click()
    wait_until(lambda: window.app.reader_error)
    assert "internet" in sheet.status.text()
    github.body = body
    button(sheet, "Tentar de novo").click()
    wait_until(lambda: window.app.reader_ready() and window.app.reader_progress is None)
    button(sheet, "Fechar").click()


def test_phone_alert_that_reads_the_screen_offers_the_download(window):
    page = next(p for p in window.findChildren(object) if type(p).__name__ == "PhonePage")
    page._offer_reader(Monitor(trigger_type="event"))
    assert not window.findChildren(ReaderSheet)
    page._offer_reader(Monitor(trigger_type="text", text_to_find="ok"))
    assert window.findChildren(ReaderSheet)
