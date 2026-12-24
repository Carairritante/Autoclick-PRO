"""Captura de ponto, cor e região direto na tela, e janelinhas que flutuam sobre tudo.

O Qt mede em pixels lógicos e o motor em pixels físicos: com a tela do Windows
em 125% ou 150% eles diferem. Toda conversão entre os dois passa por aqui.
"""
from __future__ import annotations

import base64
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QByteArray, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QPainter, QPen, QPixmap, QScreen
from PySide6.QtWidgets import QWidget

from studio.theme import color, font

_FLOATING = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)


def to_physical(point: QPoint) -> tuple[int, int]:
    """Ponto global do Qt → pixels da tela usados pelo motor."""
    screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
    origin, ratio = screen.geometry().topLeft(), screen.devicePixelRatio()
    return (round(origin.x() + (point.x() - origin.x()) * ratio),
            round(origin.y() + (point.y() - origin.y()) * ratio))


def to_logical(x: int, y: int) -> QPoint:
    """Pixels do motor → ponto global do Qt."""
    for screen in QGuiApplication.screens():
        origin, ratio = screen.geometry().topLeft(), screen.devicePixelRatio()
        if QRectF(QPointF(origin), screen.geometry().size().toSizeF() * ratio).contains(x, y):
            return QPoint(round(origin.x() + (x - origin.x()) / ratio),
                          round(origin.y() + (y - origin.y()) / ratio))
    return QPoint(x, y)


def physical_rect(widget: QWidget) -> tuple[int, int, int, int]:
    """Área do widget na tela, em pixels do motor: esquerda, topo, direita, base."""
    corner = widget.mapToGlobal(QPoint(0, 0))
    left, top = to_physical(corner)
    ratio = widget.devicePixelRatioF()
    return left, top, round(left + widget.width() * ratio), round(top + widget.height() * ratio)


@dataclass
class Picked:
    """Resultado de uma captura, em pixels do motor."""
    x: int
    y: int
    w: int = 0
    h: int = 0
    rgb: list[int] | None = None
    png: str = ""       # recorte em base64


class Capture:
    """Esconde a janela do app, captura e a traz de volta."""

    def __init__(self, window: QWidget, app) -> None:
        self._window, self._app = window, app
        self._pickers: list[_Picker] = []

    def after_countdown(self, done: Callable[[Picked], None], text: str = "Coloque o mouse no lugar") -> None:
        """Lê ponto e cor sob o cursor depois de 3 s. Funciona até em jogos em tela cheia."""
        def read() -> None:
            x, y = (int(v) for v in self._app.driver.get_position())
            try:
                rgb = [int(c) for c in self._app.driver.get_pixel_color(x, y)]
            except OSError:      # o mouse saiu da área visível
                rgb = None
            done(Picked(x, y, rgb=rgb))

        self._app.count_down(text, 3, read)

    def point(self, done: Callable[[Picked], None]) -> None:
        self._start("point", done)

    def region(self, done: Callable[[Picked], None]) -> None:
        self._start("region", done)

    def _start(self, mode: str, done: Callable[[Picked], None]) -> None:
        self._window.hide()
        QTimer.singleShot(280, lambda: self._show(mode, done))   # espera a janela sumir da tela

    def _show(self, mode: str, done: Callable[[Picked], None]) -> None:
        def finish(result: Picked | None) -> None:
            for picker in self._pickers:
                picker.close()
                picker.deleteLater()
            self._pickers = []
            self._window.show()
            self._window.raise_()
            self._window.activateWindow()
            if result:
                done(result)

        self._pickers = [_Picker(screen, mode, finish) for screen in QGuiApplication.screens()]


class _Picker(QWidget):
    """Foto da tela congelada, com lupa, para escolher um ponto ou arrastar uma região."""

    ZOOM, SPAN = 9, 13     # aumento e número de pixels mostrados na lupa

    def __init__(self, screen: QScreen, mode: str, finish: Callable[[Picked | None], None]) -> None:
        super().__init__(None, _FLOATING)
        self._shot: QPixmap = screen.grabWindow(0)
        self._image = self._shot.toImage()
        self._origin = screen.geometry().topLeft()
        self._ratio = screen.devicePixelRatio()
        self._mode, self._finish = mode, finish
        self._start: QPoint | None = None
        self._mouse = QPoint(-1000, -1000)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setGeometry(screen.geometry())
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    # ── conversões ─────────────────────────────────────────────
    def _pixel(self, point: QPoint) -> QPoint:
        """Posição no widget → pixel da foto."""
        return QPoint(max(0, min(self._image.width() - 1, int(point.x() * self._ratio))),
                      max(0, min(self._image.height() - 1, int(point.y() * self._ratio))))

    def _rgb(self, pixel: QPoint) -> list[int]:
        shade = QColor(self._image.pixel(pixel))
        return [shade.red(), shade.green(), shade.blue()]

    def _selection(self) -> QRect:
        return QRect(self._pixel(self._start), self._pixel(self._mouse)).normalized()

    # ── eventos ────────────────────────────────────────────────
    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._finish(None)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            self._finish(None)
            return
        self._mouse = event.position().toPoint()
        if self._mode == "region":
            self._start = self._mouse
            return
        pixel = self._pixel(self._mouse)
        self._finish(Picked(self._origin.x() + pixel.x(), self._origin.y() + pixel.y(), rgb=self._rgb(pixel)))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._mouse = event.position().toPoint()
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._start is None:
            return
        self._mouse = event.position().toPoint()
        area = self._selection()
        self._start = None
        if area.width() < 5 or area.height() < 5:
            self.update()          # foi um clique sem querer: deixa tentar de novo
            return
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        self._image.copy(area).save(buffer, "PNG")
        self._finish(Picked(self._origin.x() + area.x(), self._origin.y() + area.y(), area.width(), area.height(),
                            png=base64.b64encode(bytes(data)).decode("ascii")))

    # ── desenho ────────────────────────────────────────────────
    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.drawPixmap(self.rect(), self._shot)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 90))
        if self._start is not None:
            area = QRect(self._start, self._mouse).normalized()
            painter.drawPixmap(area, self._shot, QRectF(
                area.x() * self._ratio, area.y() * self._ratio,
                area.width() * self._ratio, area.height() * self._ratio).toRect())
            painter.setPen(QPen(QColor("#7db8f5"), 2))
            painter.drawRect(area)
        else:
            painter.setPen(QPen(QColor(125, 184, 245, 170), 1))
            painter.drawLine(0, self._mouse.y(), self.width(), self._mouse.y())
            painter.drawLine(self._mouse.x(), 0, self._mouse.x(), self.height())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = "Clique no ponto" if self._mode == "point" else "Arraste em volta da área"
        _paint_pill(painter, QPointF(self.width() / 2, 40), f"{text}   ·   Esc cancela")
        if self.rect().contains(self._mouse):
            self._paint_lens(painter)

    def _paint_lens(self, painter: QPainter) -> None:
        size = self.ZOOM * self.SPAN
        left = self._mouse.x() + 24 if self._mouse.x() + size + 40 < self.width() else self._mouse.x() - size - 24
        top = self._mouse.y() + 24 if self._mouse.y() + size + 64 < self.height() else self._mouse.y() - size - 60
        pixel = self._pixel(self._mouse)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#151617"))
        painter.drawRoundedRect(QRectF(left - 5, top - 5, size + 10, size + 42), 10, 10)
        half = self.SPAN // 2
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawImage(QRect(left, top, size, size),
                          self._image.copy(pixel.x() - half, pixel.y() - half, self.SPAN, self.SPAN))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#ffffff"), 1.5))
        painter.drawRect(QRectF(left + half * self.ZOOM, top + half * self.ZOOM, self.ZOOM, self.ZOOM))
        painter.setFont(font(12, 500, tabular=True))
        shade = "#{:02x}{:02x}{:02x}".format(*self._rgb(pixel))
        if self._start is not None:
            area = self._selection()
            info = f"{area.width()} × {area.height()}"
        else:
            info = f"{self._origin.x() + pixel.x()}, {self._origin.y() + pixel.y()}"
        painter.drawText(QRectF(left + 4, top + size, size, 17), Qt.AlignmentFlag.AlignVCenter, info)
        painter.drawText(QRectF(left + 4, top + size + 16, size, 17), Qt.AlignmentFlag.AlignVCenter, shade)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(shade))
        painter.drawRoundedRect(QRectF(left + size - 26, top + size + 8, 22, 22), 5, 5)


def _paint_pill(painter: QPainter, center: QPointF, text: str) -> None:
    text_font = font(14, 600)
    width = QFontMetricsF(text_font).horizontalAdvance(text) + 40
    area = QRectF(center.x() - width / 2, center.y() - 19, width, 38)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(15, 16, 17, 235))
    painter.drawRoundedRect(area, 19, 19)
    painter.setPen(QColor("#f3f3f1"))
    painter.setFont(text_font)
    painter.drawText(area, Qt.AlignmentFlag.AlignCenter, text)


class _Floating(QWidget):
    """Janelinha sem borda que o mouse atravessa."""

    def __init__(self, width: int, height: int) -> None:
        super().__init__(None, _FLOATING | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(width, height)


class CountdownBubble(_Floating):
    """Contagem no topo da tela, visível mesmo com o app escondido."""

    def __init__(self) -> None:
        super().__init__(440, 46)
        self._text = ""

    def show_count(self, text: str, left: int) -> None:
        if not left:
            self.hide()
            return
        self._show_text(f"{text} {left}…")

    def say(self, text: str, ms: int) -> None:
        """Um aviso curto, sem contagem."""
        self._show_text(text)
        QTimer.singleShot(ms, self, lambda: self.hide() if self._text == text else None)

    def _show_text(self, text: str) -> None:
        self._text = text
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.center().x() - self.width() // 2, area.top() + 24)
        self.show()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _paint_pill(painter, QPointF(self.width() / 2, self.height() / 2), self._text)


class ClickDot(_Floating):
    """Ponto azul que mostra onde o app está clicando."""

    def __init__(self) -> None:
        super().__init__(20, 20)

    def follow(self, x: int, y: int) -> None:
        self.move(to_logical(x, y) - QPoint(10, 10))
        if not self.isVisible():
            self.show()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#ffffff"), 1.5))
        painter.setBrush(color("#1f8df0"))
        painter.drawEllipse(QRectF(2, 2, 16, 16))
