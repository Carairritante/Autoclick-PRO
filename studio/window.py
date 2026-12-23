"""Janela principal: menu lateral, telas, avisos, bandeja e troca de tema."""
from __future__ import annotations

import os

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from core import paths
from core.macro_schema import MacroStep
from studio.capture import Capture, ClickDot, CountdownBubble, physical_rect
from studio.controller import Controller, read_json, write_json
from studio.dialogs import GallerySheet, WindowSheet
from studio.pages.click import ClickPage
from studio.pages.macro import MacroPage
from studio.pages.phone import PhonePage
from studio.pages.schedule import SchedulePage
from studio.pages.settings import SettingsPage
from studio.pages.shortcuts import ShortcutsPage
from studio.pages.typing import TypingPage
from studio.theme import app_icon, color, font, stylesheet, theme
from studio.widgets import Btn, Fader, Logo, Nav, PageStack, StatusPill, Toast, box, col, label, row

NAV = [("click", "Clicar"), ("type", "Digitar"), ("macro", "Macros"), ("bolt", "Atalhos"), ("clock", "Agenda"),
       ("phone", "Celular"), ("tune", "Ajustes")]
PAGES = [ClickPage, TypingPage, MacroPage, ShortcutsPage, SchedulePage, PhonePage, SettingsPage]
ONBOARDING_VERSION = 1       # aumente para mostrar as boas-vindas de novo


def window_config_path() -> str:
    return os.path.join(paths.PROFILES_DIR, "window.json")


class _Side(QWidget):
    """Barra lateral."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), color("side"))
        painter.setPen(color("line"))
        painter.drawLine(self.width() - 1, 0, self.width() - 1, self.height())


class Window(QWidget):
    def __init__(self, app: Controller) -> None:
        super().__init__()
        self.app = app
        self._quitting = self._told_tray = False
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
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, lambda n=i: self.go(n))
        QShortcut(QKeySequence("F11"), self, self._toggle_fullscreen)

    # ── montagem ───────────────────────────────────────────────
    def _build(self) -> None:
        self.nav = Nav(NAV)
        self.nav.picked.connect(self.go)
        self.status = StatusPill()
        name = label("AutoClick PRO", "", wrap=False)
        name.setFont(font(16, 600))
        name.setStyleSheet("font-size: 16px; font-weight: 600;")
        side = _Side()
        side.setFixedWidth(208)
        side.setLayout(col(row(Logo(), name, 1, spacing=10, margins=(6, 0, 0, 14)), self.nav, 1, self.status,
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
        self.tray_click = QAction("Começar a clicar", self, triggered=self.app.toggle_clicking)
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
        self.app.toast.connect(self.toast.show_text)
        self.app.countdown.connect(self.bubble.show_count)
        self.app.running_changed.connect(self._show_state)
        self.app.prefs_changed.connect(self._show_state)
        self.app.tray_note.connect(lambda text, title: self.tray.showMessage(title, text, app_icon(), 6000))
        self._show_state()

    # ── navegação ──────────────────────────────────────────────
    def go(self, index: int) -> None:
        self.nav.select(index)
        self.pages.go(index)
        self.gallery.setVisible(index < 4)

    def open_gallery(self, welcome: bool = False) -> None:
        GallerySheet(self, welcome).open(self._use_example)

    def _use_example(self, template) -> None:
        page = self.app.apply_template(template)
        if page is not None:
            self.go(page)
            note = template.warning.split("\n")[0]
            self.app.toast.emit(note or f"“{template.name}” está pronto para usar", "warning" if note else "success")

    def pick_window(self, done) -> None:
        """Escolhe uma janela aberta: `done(identificador, título)`."""
        WindowSheet(self).open(lambda found: done(*found))

    # ── estado ─────────────────────────────────────────────────
    def _show_state(self) -> None:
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
        self.status.set(text, dot)
        self.stop.set_look(key=app.prefs.hk_stop.upper())
        self.stop.setVisible(app.busy)
        self.tray.setToolTip(f"AutoClick Pro: {text.lower()}")
        self.tray_click.setText("Parar de clicar" if app.clicking else "Começar a clicar")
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
        saved = read_json(window_config_path()) or {}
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

    def _save_look(self) -> None:
        place = self.normalGeometry()
        try:
            write_json(window_config_path(), {"x": place.x(), "y": place.y(), "w": place.width(),
                                              "h": place.height(), "theme": theme.mode})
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
        self.showNormal() if self.isMinimized() else self.show()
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
