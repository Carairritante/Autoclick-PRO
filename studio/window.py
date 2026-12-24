"""Janela principal: menu lateral, telas, avisos, bandeja e troca de tema."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from core import paths, screen_reader
from core.macro_schema import MacroStep
from studio.capture import Capture, ClickDot, CountdownBubble, physical_rect
from studio.controller import Controller, read_json, write_json
from studio.dialogs import GallerySheet, ReaderSheet, ReviewSheet, WindowSheet, confirm, message
from studio.pages.click import ClickPage
from studio.pages.macro import MacroPage
from studio.pages.phone import PhonePage
from studio.pages.schedule import SchedulePage
from studio.pages.settings import SettingsPage
from studio.pages.shortcuts import ShortcutsPage
from studio.pages.typing import TypingPage
from studio.review import Issue, missing_uses, screen_uses
from studio.theme import app_icon, color, font, stylesheet, theme
from ui.templates import TEMPLATES
from studio.widgets import Btn, Fader, Logo, Nav, PageStack, Sheet, StatusPill, Toast, box, col, label, row

NAV = [("click", "Clicar"), ("type", "Digitar"), ("macro", "Macros"), ("bolt", "Atalhos"), ("clock", "Agenda"),
       ("phone", "Celular"), ("tune", "Ajustes")]
PAGES = [ClickPage, TypingPage, MacroPage, ShortcutsPage, SchedulePage, PhonePage, SettingsPage]
ONBOARDING_VERSION = 1       # aumente para mostrar as boas-vindas de novo


class _Side(QWidget):
    """Barra lateral."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), color("side"))
        painter.setPen(color("line"))
        painter.drawLine(self.width() - 1, 0, self.width() - 1, self.height())


class _KeyShield(QObject):
    """Enquanto se escolhe uma tecla, ela não pode também confirmar o painel ou escrever no campo em foco."""

    KEYS = (QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.ShortcutOverride)

    def eventFilter(self, _obj, event) -> bool:  # noqa: N802
        return event.type() in self.KEYS


class Window(QWidget):
    def __init__(self, app: Controller) -> None:
        super().__init__()
        self.app = app
        self._quitting = self._told_tray = self._made_way = False
        self.capture = Capture(self, app)
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowTitle("AutoClick Pro")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(980, 640)
        self._restore_look()
        self._build()
        self._build_tray()
        self._connect()
        for i in range(len(NAV)):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, lambda n=i: self._go_by_key(n))
        QShortcut(QKeySequence("F11"), self, self._toggle_fullscreen)

    # ── montagem ───────────────────────────────────────────────
    def _build(self) -> None:
        self.nav = Nav(NAV)
        self.nav.picked.connect(self.go)
        self.status = StatusPill()
        self.update_button = Btn(icon="down", on_click=self.ask_update)
        self.update_button.hide()
        name = label("AutoClick PRO", "", wrap=False)
        name.setFont(font(16, 600))
        name.setStyleSheet("font-size: 16px; font-weight: 600;")
        side = _Side()
        side.setFixedWidth(208)
        side.setLayout(col(row(Logo(), name, 1, spacing=10, margins=(6, 0, 0, 14)), self.nav, 1, self.update_button, self.status,
                           spacing=0, margins=(12, 20, 12, 14)))
        self.stop = Btn("Parar tudo", "danger", on_click=lambda: self.app.stop_all(self._clicked_stop))
        self.stop.hide()
        self.gallery = Btn("Exemplos", icon="book", on_click=self.open_gallery)
        self.toggle = Btn(kind="mini", on_click=lambda: self.set_theme("light" if theme.mode == "dark" else "dark"))
        self.pages = PageStack()
        for page in PAGES:
            self.pages.add(page(self))
        bar = row(1, self.stop, self.gallery, self.toggle, spacing=10, margins=(28, 12, 24, 4))
        top = box(bar)
        top.setFixedHeight(62)          # o título não pula quando um botão some
        main = col(top, self.pages, spacing=0)
        main.setStretch(1, 1)
        self.setLayout(row(side, main, spacing=0))
        self.layout().setStretch(1, 1)
        self.toast = Toast(self)
        self.bubble = CountdownBubble()
        self.dot = ClickDot()
        self._dot_timer = QTimer(self, interval=40)
        self._dot_timer.timeout.connect(self._move_dot)
        self._show_toggle()

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip("AutoClick Pro")
        menu = QMenu(self)
        self.tray_click = QAction("Começar a clicar", self, triggered=lambda: self.app.click_button())
        for action in (QAction("Mostrar", self, triggered=self.bring_back), self.tray_click,
                       QAction("Parar tudo", self, triggered=lambda: self.app.stop_all())):
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction(QAction("Sair", self, triggered=self.quit))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda why: self.bring_back()
                                    if why != QSystemTrayIcon.ActivationReason.Context else None)
        self.tray.show()

    def _connect(self) -> None:
        self.app.toast.connect(self._show_toast)
        self.app.show_issues, self.app.make_way = self._show_issues, self._make_way
        self.app.update_changed.connect(self._show_update)
        self.app.update_started.connect(self.quit)
        self._shield = _KeyShield(self)
        self.app.listening_changed.connect(self._shield_keys)
        self.app.countdown.connect(self.bubble.show_count)
        self.app.running_changed.connect(self._show_state)
        self.app.prefs_changed.connect(self._show_state)
        self.app.tray_note.connect(lambda text, title: self.tray.showMessage(title, text, app_icon(), 6000))
        self._show_state()
        self._show_update()

    def _show_toast(self, text: str, level: str) -> None:
        self.toast.show_text(text, level)
        if level in ("warning", "error") and (not self.isVisible() or self.isMinimized()):
            self.tray.showMessage("AutoClick Pro", text, app_icon(), 5000)   # escondido, ninguém veria o aviso

    def _shield_keys(self, listening: bool) -> None:
        qt = QApplication.instance()
        if listening:
            qt.installEventFilter(self._shield)
        else:       # o Qt pode receber a tecla um pouco depois do gancho
            QTimer.singleShot(150, self, lambda: None if self.app.listening else qt.removeEventFilter(self._shield))

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self.app.cancel_listen()     # foi para outro programa: o que digitar lá não é a tecla escolhida

    # ── navegação ──────────────────────────────────────────────
    def _go_by_key(self, index: int) -> None:
        if not any(sheet.isVisible() for sheet in self.findChildren(Sheet)):   # painel aberto: a tela atrás não muda
            self.go(index)

    def go(self, index: int) -> None:
        self.nav.select(index)
        self.pages.go(index)
        self.gallery.setVisible(index < 4)

    def open_gallery(self, welcome: bool = False) -> None:
        GallerySheet(self, welcome).open(self._use_example)

    def _use_example(self, template) -> None:
        text = self.app.script.type_text
        if template.type == "autokey" and text and text not in {t.config.get("type_text") for t in TEMPLATES}:
            confirm(self, "Trocar o texto?", "O texto que está na tela Digitar será substituído pelo do exemplo.",
                    "Trocar", lambda: self._apply_example(template), danger=False)
        else:
            self._apply_example(template)

    def _apply_example(self, template) -> None:
        page = self.app.apply_template(template)
        if page is None:
            return
        self.go(page)
        if "\n" in template.warning:       # passo a passo: não cabe num aviso que some
            message(self, template.name, template.warning)
        else:
            self.app.toast.emit(template.warning or f"“{template.name}” está pronto para usar",
                                "warning" if template.warning else "success")

    def pick_window(self, done) -> None:
        """Escolhe uma janela aberta: `done(identificador, título)`."""
        WindowSheet(self).open(lambda found: done(*found))

    # ── antes, durante e depois do macro ───────────────────────
    def _show_issues(self, issues: list[Issue]) -> bool:
        """Mostra os avisos se a pessoa está nesta janela. Com o app atrás de um jogo, ninguém os veria."""
        if any(issue.reader for issue in issues) and screen_reader.package():
            uses = missing_uses(self.app.driver, screen_uses(self.app, self.app.steps, self.app.stops))
            does = " e ".join(text for use, text in (("image", "procura uma imagem"), ("text", "lê um texto"))
                              if use in uses)
            # Sem ela o macro não faz o que devia: vale aparecer mesmo com outro programa na frente
            self.bring_back()
            self.offer_reader(f"Este macro {does} na tela. Para isso, o app precisa da leitura de tela.",
                              ("Executar o macro", lambda: self.app.macro_running or self.app.toggle_macro()), self.app.run_without_reader)
            return True
        if not self.isActiveWindow():
            return False
        if not self.findChildren(ReviewSheet):
            self.go(2)
            ReviewSheet(self, issues, self.pages.current.edit_step).open(lambda _yes: self.app.run_anyway(issues))
        return True

    def offer_reader(self, why: str = "", then=None, skip=None) -> bool:
        """Oferece baixar a leitura de tela. False se não há o que baixar (app rodando pelo Python)."""
        if screen_reader.package() is None:
            return False
        if not self.findChildren(ReaderSheet):
            ReaderSheet(self, why, then, skip).open()
        return True

    def _make_way(self) -> bool:
        """Minimiza a janela se ela está na frente, para o macro agir no programa de trás."""
        if not self.isActiveWindow():
            return False
        self._made_way = True
        self.setWindowState(self.windowState() | Qt.WindowState.WindowMinimized)
        self.bubble.say(f"Executando o macro. {self.app.prefs.hk_stop.upper()} para tudo.",
                        int(self.app.MAKE_WAY_S * 1000) - 250)     # some antes do primeiro passo olhar a tela
        return True

    def _come_back(self) -> None:
        if self._made_way and not self.app.macro_running:
            self._made_way = False
            if self.isMinimized() and not self._quitting:
                self.bring_back()

    # ── atualização ────────────────────────────────────────────
    def _show_update(self) -> None:
        release, percent = self.app.release, self.app.update_progress
        self.update_button.setVisible(release is not None)
        self.update_button.setEnabled(percent is None)
        if release:
            self.update_button.set_look("Atualizar" if percent is None else f"Baixando {percent}%" if percent < 100
                                        else "Instalando…")
            self.update_button.setToolTip(f"Saiu a versão {release.version}")

    def ask_update(self) -> None:
        release = self.app.release
        if not paths.INSTALLED:            # rodando pelo Python: não há o que o instalador trocar
            QDesktopServices.openUrl(QUrl(release.page))
            return
        confirm(self, f"Atualizar para a versão {release.version}?",
                f"O app baixa {release.size / 1e6:.0f} MB, fecha, instala e abre de novo sozinho. O que estiver rodando "
                "vai parar. Seus perfis, macros e atalhos continuam.", "Atualizar", self.app.install_update, danger=False)

    # ── estado ─────────────────────────────────────────────────
    def _show_state(self) -> None:
        self._come_back()
        app = self.app
        text, dot = "Pronto", "mut"
        if app.recording or app.preparing:
            text, dot = "Gravando", "red"
        elif app.paused:
            text, dot = "Macro pausado", "vision"
        elif app.macro_running:
            text, dot = "Executando macro", "green"
        elif app.clicking:
            text, dot = "Clicando", "green"
        elif app.typing:
            text, dot = "Digitando", "green"
        elif app.waiting:
            text, dot = "Começando…", "vision"
        self.status.set(text, dot)
        self.stop.set_look(key=app.prefs.hk_stop.upper())
        self.stop.setVisible(app.busy)
        self.tray.setToolTip(f"AutoClick Pro: {text.lower()}")
        self.tray_click.setText("Parar de clicar" if app.clicking or app.waiting else "Começar a clicar")
        if app.clicking and app.script.overlay:
            self._dot_timer.start()
        else:
            self._dot_timer.stop()
            self.dot.hide()

    def _move_dot(self) -> None:
        if self.app.overlay_pos:
            self.dot.follow(*self.app.overlay_pos)

    def is_click_on(self, step: MacroStep, button: QWidget) -> bool:
        """O passo gravado foi um clique neste botão?"""
        if step.x is None or step.y is None or not button.isVisible():
            return False
        left, top, right, bottom = physical_rect(button)
        return left <= step.x <= right and top <= step.y <= bottom

    def _clicked_stop(self, step: MacroStep) -> bool:
        return self.is_click_on(step, self.stop)

    # ── aparência ──────────────────────────────────────────────
    def _restore_look(self) -> None:
        saved = read_json(paths.WINDOW_PATH) or {}
        theme.set_mode(saved.get("theme", "dark"))
        QApplication.instance().setStyleSheet(stylesheet())
        self.resize(1180, 780)
        try:
            place = QRect(*(int(saved[k]) for k in ("x", "y", "w", "h")))
        except (KeyError, TypeError, ValueError):
            return
        # Só volta para o lugar antigo se ele ainda aparecer em algum monitor
        if any(screen.availableGeometry().intersected(place).width() > 200 for screen in QGuiApplication.screens()):
            self.setGeometry(place)
            if saved.get("max"):
                self.setWindowState(Qt.WindowState.WindowMaximized)

    def _save_look(self) -> None:
        place = self.normalGeometry()
        if place.isEmpty():
            place = self.geometry()      # aberta direto na bandeja, nunca apareceu
        try:
            write_json(paths.WINDOW_PATH, {"x": place.x(), "y": place.y(), "w": place.width(),
                                              "h": place.height(), "theme": theme.mode,
                                            "max": self.isMaximized()})
        except OSError:
            pass   # perder a posição da janela não atrapalha o uso

    def set_theme(self, mode: str) -> None:
        if mode == theme.mode:
            return
        fader = Fader(self)
        theme.set_mode(mode)
        QApplication.instance().setStyleSheet(stylesheet())
        self._show_toggle()
        self._paint_title_bar()
        self._save_look()
        fader.raise_()
        fader.run()

    def _show_toggle(self) -> None:
        dark = theme.mode == "dark"
        self.toggle.set_look(icon="sun" if dark else "moon")
        self.toggle.setToolTip("Modo claro" if dark else "Modo escuro")
        self.toggle.setAccessibleName(self.toggle.toolTip())

    def _paint_title_bar(self) -> None:
        self.app.driver.set_dark_mode(int(self.winId()), enable=theme.mode == "dark")

    def _toggle_fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    # ── início e fim ───────────────────────────────────────────
    def welcome(self) -> None:
        """Na primeira vez, convida a começar por um exemplo."""
        if (read_json(paths.ONBOARDING_PATH) or {}).get("version", 0) >= ONBOARDING_VERSION:
            return
        try:
            write_json(paths.ONBOARDING_PATH, {"completed": True, "version": ONBOARDING_VERSION})
        except OSError:
            pass
        self.open_gallery(welcome=True)

    def bring_back(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)   # maximizada continua maximizada
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._paint_title_bar()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.showNormal()

    def closeEvent(self, event) -> None:  # noqa: N802
        """Fechar só esconde: atalhos, agenda e celular continuam funcionando."""
        if self._quitting or not self.tray.isSystemTrayAvailable():
            self.quit()
            return
        event.ignore()
        self._save_look()
        self.hide()
        if not self._told_tray:
            self._told_tray = True
            self.tray.showMessage("O AutoClick Pro continua aberto",
                                  "Clique no ícone perto do relógio para voltar, ou com o botão direito para sair.",
                                  app_icon(), 5000)

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._save_look()
        self.app.shutdown()
        self.tray.hide()
        self.hide()
        QApplication.instance().quit()
