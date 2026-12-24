"""Componentes da interface: tudo que tem animação, hover ou desenho próprio."""
from __future__ import annotations

import ctypes
import math
import sys
from collections.abc import Callable, Iterable

from PySide6.QtCore import (QEasingCurve, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QFontMetricsF, QIntValidator, QPainter, QPainterPath, QPen, QPixmap,
                           QTransform)
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QFrame, QGraphicsOpacityEffect, QHBoxLayout,
                               QLabel, QLineEdit, QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget)

from shiboken6 import isValid

from studio.theme import color, font, mix, paint_icon, theme

Q = QEasingCurve.Type
HAND = Qt.CursorShape.PointingHandCursor


# ─────────────────────────────────────────────────────────────
# Animação
# ─────────────────────────────────────────────────────────────
def _system_wants_motion() -> bool:
    """Respeita "Efeitos de animação" desligado nas configurações do Windows."""
    if sys.platform != "win32":
        return True
    enabled = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    return bool(enabled.value)


class Motion:
    enabled = _system_wants_motion()


class Anim:
    """Valor que desliza até o alvo e chama `on_value` a cada quadro."""

    def __init__(self, owner: QWidget, on_value: Callable[[float], None] | None = None,
                 ms: int = 180, curve: Q = Q.OutCubic, value: float = 0.0) -> None:
        self.value = value
        self._on_value = on_value or (lambda _v: owner.update())
        self._on_done: Callable[[], None] | None = None
        self._driver = QVariantAnimation(owner)
        self._driver.setDuration(ms)
        self._driver.setEasingCurve(curve)
        self._driver.valueChanged.connect(self._tick)
        self._driver.finished.connect(self._finish)

    def _tick(self, value: float) -> None:
        self.value = float(value)
        self._on_value(self.value)

    def _finish(self) -> None:
        done, self._on_done = self._on_done, None
        if done:
            done()

    def to(self, target: float, done: Callable[[], None] | None = None) -> None:
        self._driver.stop()
        self._on_done = done
        if not Motion.enabled:
            self._tick(target)
            self._finish()
            return
        self._driver.setStartValue(float(self.value))
        self._driver.setEndValue(float(target))
        self._driver.start()

    def jump(self, value: float) -> None:
        self._driver.stop()
        self._on_done = None
        self._tick(value)


def rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


def _painter(widget: QWidget) -> QPainter:
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    return painter


def _focus_ring(painter: QPainter, widget: QWidget, rect: QRectF, radius: float) -> None:
    """Contorno de foco, só quando se navega pelo teclado."""
    if widget.hasFocus() and widget.property("kbd_focus"):
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color("focus"), 2))
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)


class _FocusMixin:
    """Marca se o foco veio do teclado, para não mostrar contorno a cada clique."""

    def focusInEvent(self, event) -> None:  # noqa: N802
        reasons = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self.setProperty("kbd_focus", event.reason() in reasons)
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self.update()


class _EnterMixin:
    """Enter aciona o botão em foco, como no resto do Windows. Sem isso, subiria até o painel e o confirmaria."""

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
        else:
            super().keyPressEvent(event)


# ─────────────────────────────────────────────────────────────
# Textos e disposição
# ─────────────────────────────────────────────────────────────
def label(text: str = "", kind: str = "", wrap: bool = True) -> QLabel:
    """Texto. `kind`: h1, h2, mut, small, error, code ou vazio."""
    widget = QLabel(text)
    widget.setObjectName(kind)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def row(*items, spacing: int = 12, margins: tuple = (0, 0, 0, 0)) -> QHBoxLayout:
    """Linha de widgets; um número vira espaço que estica."""
    return _fill(QHBoxLayout(), items, spacing, margins)


def col(*items, spacing: int = 12, margins: tuple = (0, 0, 0, 0)) -> QVBoxLayout:
    return _fill(QVBoxLayout(), items, spacing, margins)


def _fill(layout, items: Iterable, spacing: int, margins: tuple):
    layout.setSpacing(spacing)
    layout.setContentsMargins(*margins)
    for item in items:
        if isinstance(item, int):
            layout.addStretch(item)
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


def box(layout) -> QWidget:
    widget = QWidget()
    widget.setObjectName("plain")
    widget.setLayout(layout)
    return widget


def clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


class Card(QFrame):
    """Painel com borda que acende quando o mouse passa."""

    def __init__(self, title: str = "", *items, spacing: int = 12, fill: str = "card") -> None:
        super().__init__()
        self._fill = fill
        self._hover = Anim(self, ms=200)
        self.body = _fill(QVBoxLayout(self), (), spacing, (18, 16, 18, 18))
        if title:
            self.body.addWidget(label(title, "h2"))
        for item in items:
            if isinstance(item, QWidget):
                self.body.addWidget(item)
            elif isinstance(item, int):
                self.body.addStretch(item)
            else:
                self.body.addLayout(item)

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setBrush(color(self._fill))
        painter.setPen(QPen(mix("line", "line2", self._hover.value), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 14, 14)


# ─────────────────────────────────────────────────────────────
# Botões
# ─────────────────────────────────────────────────────────────
class Btn(_EnterMixin, _FocusMixin, QAbstractButton):
    """Botão com hover suave. `kind`: primary, soft, danger, chip ou mini (só ícone)."""

    HEIGHT = {"primary": 58, "soft": 44, "danger": 44, "chip": 32, "mini": 32}
    RADIUS = {"primary": 12, "soft": 10, "danger": 10, "chip": 8, "mini": 8}

    def __init__(self, text: str = "", kind: str = "soft", icon: str = "", key: str = "",
                 on_click: Callable[[], None] | None = None, tip: str = "") -> None:
        super().__init__()
        self._kind, self._icon, self._key = kind, icon, key
        self._hover = Anim(self)
        self._danger = Anim(self, ms=240, value=float(kind == "danger"))
        self._press = Anim(self, ms=90)
        self.setText(text)
        self.setCursor(HAND)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.pressed.connect(lambda: self._press.to(1))
        self.released.connect(lambda: self._press.to(0))
        if tip:
            self.setToolTip(tip)
            self.setAccessibleName(tip)
        if on_click:
            self.clicked.connect(lambda _checked=False: on_click())

    def set_look(self, text: str | None = None, key: str | None = None, danger: bool | None = None,
                 icon: str | None = None) -> None:
        if text is not None:
            self.setText(text)
        if key is not None:
            self._key = key
        if icon is not None:
            self._icon = icon
        if danger is not None:
            self._danger.to(float(danger))
        self.updateGeometry()
        self.update()

    @property
    def key(self) -> str:
        return self._key

    def _font(self):
        size = {"primary": 16, "chip": 13}.get(self._kind, 14)
        return font(size, 600 if self._kind in ("primary", "danger", "chip") else 500)

    def _content_width(self) -> float:
        width = QFontMetricsF(self._font()).horizontalAdvance(self.text()) if self.text() else 0
        if self._icon:
            width += 18 + (8 if self.text() else 0)
        if self._key:
            width += QFontMetricsF(font(13, 600)).horizontalAdvance(self._key) + 16 + 12
        return width

    def sizeHint(self) -> QSize:  # noqa: N802
        height = self.HEIGHT[self._kind]
        if self._kind == "mini":
            return QSize(height, height)
        padding = {"primary": 48, "chip": 22}.get(self._kind, 32)
        return QSize(math.ceil(self._content_width() + padding), height)

    minimumSizeHint = sizeHint  # noqa: N815

    def enterEvent(self, _event) -> None:  # noqa: N802
        if self.isEnabled():
            self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.EnabledChange:
            self.setCursor(HAND if self.isEnabled() else Qt.CursorShape.ArrowCursor)
            self._hover.to(0)
        super().changeEvent(event)

    def _colors(self):
        hover, danger = self._hover.value, self._danger.value
        if self._kind == "primary":
            fill = mix(mix("acc", "acc_h", hover), mix("red", "red_h", hover), danger)
            return fill, mix("acc_ink", "#ffffff", danger), None
        if self._kind == "danger" or danger > 0:
            fill = mix(mix("card", "hover", hover), mix("red", "red_h", hover), danger)
            return fill, mix("ink", "#ffffff", danger), None
        if self._kind == "soft":
            return mix("card", "hover", hover), color("ink"), color("line2")
        if self._kind == "chip":
            return mix("field", "acc", hover), mix("ink", "acc_ink", hover), None
        return color("hover", hover), mix("mut", "ink", hover), None

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        if not self.isEnabled():
            painter.setOpacity(.45)
        hover, press = self._hover.value, self._press.value
        fill, ink, border = self._colors()
        radius = self.RADIUS[self._kind]
        lift = {"primary": 2, "mini": 0}.get(self._kind, 1) * hover * (1 - press)
        inset = 3 if self._kind == "primary" else 0
        rect = QRectF(self.rect()).adjusted(inset + .5, inset + 1.5 * (inset or self._kind != "mini"),
                                            -inset - .5, -inset - .5)
        rect.translate(0, -lift)
        if press:
            rect.adjust(press, press * .7, -press, -press * .7)
        if self._kind == "primary" and hover:   # brilho em volta
            painter.setPen(Qt.PenStyle.NoPen)
            for spread in (4.0, 2.6, 1.3):
                glow = mix(fill, "ink", .1)
                glow.setAlphaF(.11 * hover)
                painter.setBrush(glow)
                painter.drawRoundedRect(rect.adjusted(-spread, -spread, spread, spread + 1),
                                        radius + spread, radius + spread)
        painter.setBrush(fill)
        painter.setPen(QPen(border, 1) if border else Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, radius, radius)
        self._paint_content(painter, rect, ink)
        _focus_ring(painter, self, rect, radius)

    def _paint_content(self, painter: QPainter, rect: QRectF, ink) -> None:
        text_font = self._font()
        x = rect.center().x() - self._content_width() / 2
        middle = rect.center().y()
        if self._icon:
            if self._icon == "dot":
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(ink)
                painter.drawEllipse(QPointF(x + 7, middle), 5, 5)
            else:
                paint_icon(painter, self._icon, x, middle - 9, ink, 18)
            x += 18 + (8 if self.text() else 0)
        painter.setPen(ink)
        if self.text():
            painter.setFont(text_font)
            width = QFontMetricsF(text_font).horizontalAdvance(self.text())
            painter.drawText(QRectF(x, rect.top(), width + 2, rect.height()),
                             Qt.AlignmentFlag.AlignVCenter, self.text())
            x += width + 12
        if self._key:
            key_font = font(13, 600)
            width = QFontMetricsF(key_font).horizontalAdvance(self._key) + 16
            badge = QRectF(x, middle - 12, width, 24)
            shade = mix(ink, ink, 0)
            shade.setAlphaF(.14)
            painter.setBrush(shade)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge, 6, 6)
            painter.setPen(ink)
            painter.setFont(key_font)
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, self._key)


class Switch(_FocusMixin, QAbstractButton):
    """Chave liga/desliga."""

    changed = Signal(bool)

    def __init__(self, name: str = "", on: bool = False) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(on)
        self.setAccessibleName(name)
        self.setCursor(HAND)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedSize(52, 34)
        self._pos = Anim(self, ms=260, curve=Q.OutBack, value=float(on))
        self._hover = Anim(self)
        self.toggled.connect(lambda value: self._pos.to(float(value)))
        self.clicked.connect(lambda value: self.changed.emit(bool(value)))

    def set(self, on: bool) -> None:
        """Muda sem emitir `changed`."""
        self.setChecked(bool(on))

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        track = QRectF(4, 4, 44, 26)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("ink", .09 * self._hover.value))
        painter.drawRoundedRect(track.adjusted(-4, -4, 4, 4), 17, 17)
        painter.setBrush(mix("off", "blue", self._pos.value))
        painter.drawRoundedRect(track, 13, 13)
        painter.setBrush(color("#ffffff"))
        painter.drawEllipse(QRectF(7 + 18 * self._pos.value, 7, 20, 20))
        _focus_ring(painter, self, track.adjusted(-3, -3, 3, 3), 16)


class SwitchLine(QWidget):
    """Linha com texto à esquerda e chave à direita; clicar no texto também alterna."""

    changed = Signal(bool)

    def __init__(self, text: str, on: bool = False, hint: str = "") -> None:
        super().__init__()
        self.switch = Switch(text, on)
        texts = col(label(text), spacing=1)
        if hint:
            texts.addWidget(label(hint, "small"))
        self.setLayout(row(texts, self.switch, margins=(0, 3, 0, 3)))
        self.layout().setStretch(0, 1)
        self.setMinimumHeight(42)
        self.setCursor(HAND)
        self.switch.changed.connect(self.changed)

    def set(self, on: bool) -> None:
        self.switch.set(on)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.rect().contains(event.position().toPoint()):
            self.switch.click()


class Segmented(_FocusMixin, QWidget):
    """Escolha única com marcador que desliza."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str = "", name: str = "") -> None:
        super().__init__()
        self.options = options
        self.value = value or options[0][0]
        self._over = -1
        self._pos = Anim(self, ms=300, curve=Q.OutBack, value=float(self._index()))
        self.setAccessibleName(name)
        self.setMouseTracking(True)
        self.setCursor(HAND)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedHeight(44)
        self.setMinimumWidth(sum(self._widths()) + 8)

    def _widths(self) -> list[float]:
        metrics = QFontMetricsF(font(14, 600))
        return [metrics.horizontalAdvance(text) + 18 for _key, text in self.options]

    def _index(self) -> int:
        return next((i for i, (key, _t) in enumerate(self.options) if key == self.value), 0)

    def _slot(self, position: float) -> QRectF:
        width = (self.width() - 8) / len(self.options)
        return QRectF(4 + width * position, 4, width, self.height() - 8)

    def set(self, value: str) -> None:
        """Muda sem emitir `changed`."""
        self.value = value
        self._pos.to(self._index())

    def pick(self, index: int) -> None:
        key = self.options[max(0, min(len(self.options) - 1, index))][0]
        if key != self.value:
            self.set(key)
            self.changed.emit(key)

    def _at(self, x: float) -> int:
        return int(max(0, min(len(self.options) - 1, (x - 4) // ((self.width() - 8) / len(self.options)))))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.rect().contains(event.position().toPoint()):
            self.pick(self._at(event.position().x()))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._over = self._at(event.position().x())
        self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._over = -1
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
        else:
            self.pick(self._index() + step)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("field"))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)
        thumb = self._slot(max(-.03, min(len(self.options) - .97, self._pos.value)))
        painter.setBrush(color("#000000", .14))
        painter.drawRoundedRect(thumb.translated(0, 1), 7, 7)
        painter.setBrush(color("thumb"))
        painter.drawRoundedRect(thumb, 7, 7)
        for i, (key, text) in enumerate(self.options):
            chosen = key == self.value
            painter.setPen(color("ink" if chosen or i == self._over else "mut"))
            painter.setFont(font(14, 600 if chosen else 400))
            painter.drawText(self._slot(i), Qt.AlignmentFlag.AlignCenter, text)
        _focus_ring(painter, self, QRectF(self.rect()), 10)


class KeyCap(_EnterMixin, _FocusMixin, QAbstractButton):
    """Mostra uma tecla; pisca enquanto espera a nova."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self._waiting = False
        self._blink = 0
        self._hover = Anim(self)
        self._timer = QTimer(self, interval=60)
        self._timer.timeout.connect(self._tick)
        self.setText(text)
        self.setCursor(HAND)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedHeight(36)
        self.setMinimumWidth(104)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(max(104, round(QFontMetricsF(font(14, 600)).horizontalAdvance(self.text())) + 28), 36)

    @property
    def waiting(self) -> bool:
        return self._waiting

    def set_waiting(self, waiting: bool) -> None:
        self._waiting, self._blink = waiting, 0
        self._timer.start() if waiting else self._timer.stop()
        self.update()

    def _tick(self) -> None:
        self._blink += 1
        self.update()

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("acc") if self._waiting else mix("field", "hover", self._hover.value))
        if self._waiting:
            painter.setOpacity(.72 + .28 * math.cos(self._blink * .28))
        rect = QRectF(self.rect())
        painter.drawRoundedRect(rect, 8, 8)
        painter.setPen(color("acc_ink" if self._waiting else "ink"))
        painter.setFont(font(14, 600))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Aperte…" if self._waiting else self.text())
        _focus_ring(painter, self, rect, 8)


# ─────────────────────────────────────────────────────────────
# Campos
# ─────────────────────────────────────────────────────────────
class NumField(QWidget):
    """Campo numérico; setas e roda do mouse mudam o valor. `allow_empty` aceita vazio."""

    changed = Signal(str)

    def __init__(self, value: str = "0", low: int = 0, high: int = 999_999, unit: str = "",
                 width: int = 96, allow_empty: bool = False, name: str = "") -> None:
        super().__init__()
        self.low, self.high = low, high
        self.edit = QLineEdit(str(value))
        self.edit.setValidator(QIntValidator(low, high, self))
        self.edit.setFixedWidth(width)
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.setAccessibleName(name or unit)
        self.edit.installEventFilter(self)
        self._allow_empty = allow_empty
        self.edit.textEdited.connect(self.changed)
        self.setLayout(row(self.edit, spacing=8))
        if unit:
            self.layout().addWidget(label(unit, "mut", wrap=False))
        self.layout().addStretch(1)

    def text(self) -> str:
        return self.edit.text()

    def set(self, value) -> None:
        if str(value) != self.edit.text():
            self.edit.setText(str(value))

    def _fix(self) -> None:
        """Ao sair do campo, troca vazio ou valor fora do limite por um que vale."""
        text = self.edit.text()
        if text.strip("-"):
            fixed = str(max(self.low, min(self.high, int(text))))
        else:
            fixed = "" if self._allow_empty else str(max(self.low, min(self.high, 0)))
        if fixed != text:
            self.edit.setText(fixed)
            self.changed.emit(fixed)

    def _bump(self, delta: int) -> None:
        try:
            value = int(self.edit.text())
        except ValueError:
            value = self.low
        self.edit.setText(str(max(self.low, min(self.high, value + delta))))
        self.changed.emit(self.edit.text())

    def eventFilter(self, _obj, event) -> bool:  # noqa: N802
        # O Qt não emite editingFinished quando o valor é inválido, justo o caso a corrigir
        if event.type() == QEvent.Type.FocusOut or (
                event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            self._fix()
            return False
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            self._bump(step if event.key() == Qt.Key.Key_Up else -step)
            return True
        if event.type() == QEvent.Type.Wheel and self.edit.hasFocus():
            self._bump(1 if event.angleDelta().y() > 0 else -1)
            return True
        return False


class Select(QComboBox):
    """Lista de escolha. Opções: [(valor, texto), ...]."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str = "", name: str = "") -> None:
        super().__init__()
        self._hover = Anim(self)
        self.setAccessibleName(name)
        self.setCursor(HAND)
        self.setMinimumHeight(42)
        self.set_options(options, value)
        self.activated.connect(lambda _i: self.changed.emit(self.value))

    @property
    def value(self) -> str:
        return self.currentData() or ""

    def set_options(self, options: list[tuple[str, str]], value: str = "") -> None:
        self.clear()
        for key, text in options:
            self.addItem(text, key)
        self.set(value)

    def set(self, value: str) -> None:
        self.setCurrentIndex(max(0, self.findData(value)))

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()   # rolar a página não pode trocar a opção

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setBrush(mix("field", "hover", self._hover.value))
        painter.setPen(QPen(color("focus"), 1) if self.hasFocus() else Qt.PenStyle.NoPen)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.drawRoundedRect(rect, 10, 10)
        painter.setPen(color("ink"))
        painter.setFont(font(15))
        text = QFontMetricsF(font(15)).elidedText(self.currentText(), Qt.TextElideMode.ElideRight,
                                                  self.width() - 48)
        painter.drawText(rect.adjusted(12, 0, -34, 0), Qt.AlignmentFlag.AlignVCenter, text)
        paint_icon(painter, "chevron", self.width() - 29, self.height() / 2 - 9, color("mut"), 18)


class Slider(QSlider):
    """Barra deslizante."""

    def __init__(self, low: int, high: int, value: int, name: str = "") -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(low, high)
        self.setValue(value)
        self.setAccessibleName(name)
        self.setCursor(HAND)
        self.setFixedHeight(30)
        self._hover = Anim(self)

    def _to_value(self, x: float) -> int:
        span = max(1, self.width() - 24)
        return round(self.minimum() + (self.maximum() - self.minimum()) * max(0., min(1., (x - 12) / span)))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.setSliderDown(True)
        self.setValue(self._to_value(event.position().x()))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self.setValue(self._to_value(event.position().x()))

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        self.setSliderDown(False)

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        middle, span = self.height() / 2, self.width() - 24
        ratio = (self.value() - self.minimum()) / max(1, self.maximum() - self.minimum())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("field"))
        painter.drawRoundedRect(QRectF(12, middle - 3, span, 6), 3, 3)
        painter.setBrush(color("blue"))
        painter.drawRoundedRect(QRectF(12, middle - 3, span * ratio, 6), 3, 3)
        knob = QPointF(12 + span * ratio, middle)
        painter.setBrush(color("blue", .2 * max(self._hover.value, float(self.hasFocus()))))
        painter.drawEllipse(knob, 13, 13)
        painter.setBrush(color("blue"))
        painter.drawEllipse(knob, 8, 8)
        painter.setBrush(color("#ffffff"))
        painter.drawEllipse(knob, 3.5, 3.5)


class Collapse(Card):
    """Cartão que abre e fecha com animação."""

    def __init__(self, title: str, content: QWidget) -> None:
        super().__init__(spacing=0)
        self.open = False
        self._content = content
        self._header = _CollapseHeader(title, self.toggle)
        self._clip = QWidget()
        content.setParent(self._clip)
        self._clip.setFixedHeight(0)
        self._size = Anim(self, self._apply, ms=300, curve=Q.OutCubic)
        self.body.addWidget(self._header)
        self.body.addWidget(self._clip)
        self.body.setContentsMargins(18, 10, 18, 10)
        content.hide()

    def toggle(self) -> None:
        self.open = not self.open
        self._content.show()
        self._size.to(float(self.open), lambda: self._content.setVisible(self.open))

    def _apply(self, value: float) -> None:
        self._header.turn = value
        self._header.update()
        self._place(value)

    def _place(self, value: float) -> None:
        width = self._clip.width()
        layout = self._content.layout()
        height = layout.heightForWidth(width) if layout.hasHeightForWidth() else layout.sizeHint().height()
        self._content.setGeometry(0, 0, width, height)
        self._clip.setFixedHeight(round(height * value))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.open:
            QTimer.singleShot(0, self, self.refresh)

    def refresh(self) -> None:
        """Recalcula a altura depois que o conteúdo muda de tamanho."""
        if self.open:
            self._place(self._size.value)


class _CollapseHeader(_EnterMixin, _FocusMixin, QAbstractButton):
    def __init__(self, title: str, on_click: Callable[[], None]) -> None:
        super().__init__()
        self.turn = 0.0
        self.setText(title)
        self.setCursor(HAND)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedHeight(36)
        self.clicked.connect(lambda _c=False: on_click())

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setPen(color("ink"))
        painter.setFont(font(15, 600))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, self.text())
        center = QPointF(self.width() - 12, self.height() / 2)
        painter.setTransform(QTransform().translate(center.x(), center.y()).rotate(180 * self.turn))
        paint_icon(painter, "chevron", -9, -9, color("mut"), 18)
        painter.resetTransform()
        _focus_ring(painter, self, QRectF(self.rect()), 8)


# ─────────────────────────────────────────────────────────────
# Linhas de lista
# ─────────────────────────────────────────────────────────────
class RuleRow(QFrame):
    """Item de lista: destaque, texto, ações que aparecem no hover e chave opcional."""

    toggled = Signal(bool)

    def __init__(self, lead: str, title: str, sub: str = "", on: bool | None = None,
                 actions: list[tuple[str, str, Callable[[], None]]] = (), big: bool = False) -> None:
        super().__init__()
        self._hover = Anim(self, self._on_hover, ms=200)
        self.setMinimumHeight(62)
        layout = row(spacing=14, margins=(14, 8, 10, 8))
        self.setLayout(layout)
        self.lead = _Lead(lead, big, on is not False) if lead else None
        if self.lead:
            layout.addWidget(self.lead)
        texts = col(label(title), spacing=1)
        if sub:
            texts.addWidget(label(sub, "small"))
        layout.addLayout(texts, 1)
        self._actions = QWidget()
        self._actions.setLayout(row(spacing=0, *(
            Btn(kind="mini", icon=icon, tip=tip, on_click=run) for icon, tip, run in actions)))
        self._fade = QGraphicsOpacityEffect(self._actions, opacity=.4)
        self._actions.setGraphicsEffect(self._fade)
        layout.addWidget(self._actions)
        if on is not None:
            self.switch = Switch(title, on)
            self.switch.changed.connect(self._switched)
            layout.addWidget(self.switch)

    def _switched(self, on: bool) -> None:
        if self.lead:
            self.lead.active = on
            self.lead.update()
        self.toggled.emit(on)

    def _on_hover(self, value: float) -> None:
        self._fade.setOpacity(.4 + .6 * value)
        self.update()

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setBrush(mix("card", "row_h", self._hover.value))
        painter.setPen(QPen(mix("line", "line2", self._hover.value), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)


class _Lead(QWidget):
    """Etiqueta (sigla, tipo) ou horário grande no começo da linha."""

    def __init__(self, text: str, big: bool, active: bool) -> None:
        super().__init__()
        self._text, self._big, self.active = text, big, active
        self._font = font(24, 600, tabular=True) if big else font(14, 600)
        width = QFontMetricsF(self._font).horizontalAdvance(text)
        self.setFixedSize(math.ceil(width + (4 if big else 20)), 34)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        if not self._big:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color("field"))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0, 2, 0, -2), 8, 8)
        painter.setPen(color("ink" if self.active else "mut"))
        painter.setFont(self._font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)


class Empty(QFrame):
    """Convite que aparece quando uma lista está vazia."""

    def __init__(self, title: str, text: str) -> None:
        super().__init__()
        self.setLayout(col(1, self._center(label(title, "h2")), self._center(label(text, "mut")), 1,
                           spacing=6, margins=(24, 28, 24, 28)))

    @staticmethod
    def _center(widget: QLabel) -> QLabel:
        widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return widget

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        pen = QPen(color("line2"), 1, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)


# ─────────────────────────────────────────────────────────────
# Desenhos: logo, alvo animado e celular
# ─────────────────────────────────────────────────────────────
def _cursor_path() -> QPainterPath:
    path = QPainterPath(QPointF(100, 100))
    for x, y in ((107, 158), (121, 145), (133, 172), (146, 166), (134, 140), (153, 138)):
        path.lineTo(x, y)
    path.closeSubpath()
    return path


class Logo(QWidget):
    def __init__(self, size: int = 26) -> None:
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("#0b0b0c"))
        painter.drawRoundedRect(QRectF(self.rect()), 7, 7)
        painter.scale(self.width() / 200, self.height() / 200)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color("#ffffff", .5), 7))
        painter.drawEllipse(QPointF(100, 100), 62, 62)
        painter.setPen(QPen(color("#ffffff"), 9))
        painter.drawEllipse(QPointF(100, 100), 32, 32)
        painter.fillPath(_cursor_path(), color("#ffffff"))


class Hero(QWidget):
    """Cursor sobre círculos: responde ao mouse e emite ondas enquanto clica."""

    RINGS = ((22, 2.6, 1.0, 0), (44, 2.0, .75, .05), (66, 1.6, .5, .09), (88, 1.2, .3, .12))

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(170, 170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._hover = Anim(self, ms=500, curve=Q.OutBack)
        self._time = 0.0
        self._pulse = 1.0
        self._on = Anim(self, ms=300)
        self._timer = QTimer(self, interval=16)
        self._timer.timeout.connect(self._tick)

    def set_running(self, running: bool, interval_ms: int = 1000) -> None:
        self._pulse = max(.6, interval_ms / 1000)   # mais rápido que isso incomoda a vista
        self._time = 0.0
        self._on.to(float(running), None if running else self._timer.stop)
        if running and Motion.enabled:
            self._timer.start()

    def _tick(self) -> None:
        self._time += self._timer.interval() / 1000
        if self.isVisible():
            self.update()

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        scale = min(self.width(), self.height()) / 214
        painter.translate(self.width() / 2, self.height() / 2)
        painter.scale(scale, scale)
        for i in range(3):
            phase = (self._time / 1.8 + i / 3) % 1
            painter.setPen(QPen(color("focus", .9 * (1 - phase) * self._on.value), 2))
            painter.drawEllipse(QPointF(0, 0), 92 * (.3 + .85 * phase), 92 * (.3 + .85 * phase))
        for radius, width, alpha, grow in self.RINGS:
            painter.setPen(QPen(color("focus", alpha), width))
            size = radius * (1 + grow * self._hover.value)
            painter.drawEllipse(QPointF(0, 0), size, size)
        tap = math.sin(math.pi * ((self._time / self._pulse) % 1)) * self._on.value
        painter.scale(1 - .1 * tap, 1 - .1 * tap)
        painter.translate(-100, -100)
        painter.setPen(QPen(color("side"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(color("#ffffff" if theme.mode == "dark" else "ink"))
        painter.drawPath(_cursor_path())


class PhoneMock(QWidget):
    """Celular ilustrado que mostra os últimos avisos."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(232, 420)
        self._notes: list[tuple[str, str]] = []
        self._on = Anim(self, ms=300)
        self._drop = Anim(self, ms=450, curve=Q.OutBack, value=1)
        self._hover = Anim(self, ms=350)

    def set_connected(self, connected: bool) -> None:
        self._on.to(float(connected))

    def notify(self, title: str, text: str) -> None:
        self._notes = [(title, text), *self._notes][:3]
        self._drop.jump(0)
        self._drop.to(1)

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        from datetime import datetime
        dark = theme.mode == "dark"
        painter = _painter(self)
        painter.translate(0, -6 * self._hover.value)
        shell = QRectF(6, 12, 220, 400)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("#33363a" if dark else "#26282b"))
        painter.drawRoundedRect(shell, 34, 34)
        screen = shell.adjusted(9, 9, -9, -9)
        painter.setBrush(color("#172c42" if dark else "#1b4a7c"))
        painter.drawRoundedRect(screen, 26, 26)
        painter.setBrush(color("#000000"))
        painter.drawRoundedRect(QRectF(screen.center().x() - 29, screen.top() + 10, 58, 14), 7, 7)
        painter.setClipPath(rounded(screen, 26))
        painter.setOpacity(.35 + .65 * self._on.value)
        white = color("#ffffff")
        painter.setPen(white)
        painter.setFont(font(44, 400, tabular=True))
        painter.drawText(QRectF(screen.left(), screen.top() + 34, screen.width(), 58),
                         Qt.AlignmentFlag.AlignCenter, datetime.now().strftime("%H:%M"))
        base = painter.opacity()
        y = screen.top() + 104
        flags = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft
        for i, (title, text) in enumerate(self._notes):
            appear = self._drop.value if i == 0 else 1
            width = screen.width() - 44
            height = min(76, QFontMetricsF(font(13)).boundingRect(
                QRectF(0, 0, width, 300), flags, text).height()) + 36
            top = y - 24 * (1 - appear) if i == 0 else y
            painter.setOpacity(base * max(0., min(1., appear)))
            note = QRectF(screen.left() + 10, top, screen.width() - 20, height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color("#ffffff", .16))
            painter.drawRoundedRect(note, 14, 14)
            painter.setPen(white)
            painter.setFont(font(13, 600))
            painter.drawText(note.adjusted(12, 8, -12, 0), Qt.AlignmentFlag.AlignLeft, title)
            painter.setFont(font(13))
            painter.drawText(note.adjusted(12, 26, -12, -6), flags, text)
            y += (height + 8) * max(0., min(1., appear))


# ─────────────────────────────────────────────────────────────
# Navegação, páginas e avisos
# ─────────────────────────────────────────────────────────────
class _NavItem(_EnterMixin, _FocusMixin, QAbstractButton):
    def __init__(self, icon: str, text: str) -> None:
        super().__init__()
        self._icon = icon
        self.active = Anim(self)
        self._hover = Anim(self, ms=240, curve=Q.OutBack)
        self.setText(text)
        self.setFixedHeight(46)
        self.setCursor(HAND)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        hover, active = self._hover.value, self.active.value
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("ink", max(0, .07 * hover * (1 - active))))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)
        ink = mix("mut", "ink", max(hover, active))
        paint_icon(painter, self._icon, 14 + round(3 * hover), 13, ink)
        painter.setPen(ink)
        painter.setFont(font(15, 500))
        painter.drawText(self.rect().adjusted(46, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        _focus_ring(painter, self, QRectF(self.rect()), 10)


class Nav(QWidget):
    """Menu lateral com marcador que desliza até a tela escolhida."""

    picked = Signal(int)

    def __init__(self, items: list[tuple[str, str]]) -> None:
        super().__init__()
        self.items = [_NavItem(icon, text) for icon, text in items]
        self.setLayout(col(*self.items, spacing=0))
        self._pos = Anim(self, ms=340, curve=Q.OutBack)
        for i, item in enumerate(self.items):
            item.clicked.connect(lambda _c=False, n=i: self.picked.emit(n))
        self.items[0].active.jump(1)

    def select(self, index: int) -> None:
        self._pos.to(index)
        for i, item in enumerate(self.items):
            item.active.to(float(i == index))
            item.setProperty("selected", i == index)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("field" if theme.mode == "dark" else "thumb"))
        top = 46 * self._pos.value
        painter.drawRoundedRect(QRectF(0, top, self.width(), 46), 10, 10)
        painter.setBrush(color("blue"))
        painter.drawRoundedRect(QRectF(0, top + 13, 3, 20), 1.5, 1.5)


class StatusPill(QWidget):
    """Bolinha e texto com o que o app está fazendo."""

    def __init__(self) -> None:
        super().__init__()
        self._text, self._dot, self._phase = "Pronto", "mut", 0
        self._timer = QTimer(self, interval=50)
        self._timer.timeout.connect(self._tick)
        self.setFixedHeight(28)

    def set(self, text: str, dot: str = "mut") -> None:
        self._text, self._dot, self._phase = text, dot, 0
        busy = dot != "mut" and Motion.enabled
        self._timer.start() if busy else self._timer.stop()
        self.setAccessibleName(text)
        self.update()

    def _tick(self) -> None:
        self._phase += 1
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color(self._dot, .72 + .28 * math.cos(self._phase * .26)))
        painter.drawEllipse(QPointF(14, 14), 4, 4)
        painter.setPen(color("mut" if self._dot == "mut" else "ink"))
        painter.setFont(font(13))
        painter.drawText(self.rect().adjusted(26, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self._text)


class Page(QScrollArea):
    """Uma tela: cabeçalho e conteúdo com rolagem vertical."""

    def __init__(self, title: str, subtitle: str) -> None:
        super().__init__()
        self.setObjectName("plain")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.content = QWidget()
        self.content.setObjectName("page")
        self.stack = _fill(QVBoxLayout(self.content), (), 18, (28, 6, 28, 28))
        self.setWidget(self.content)
        self.title = label(title, "h1")
        self.subtitle = label(subtitle, "mut")
        self.head = row(col(self.title, self.subtitle, spacing=3), spacing=10)
        self.head.setStretch(0, 1)
        self.stack.addWidget(box(self.head))


class PageStack(QWidget):
    """Troca de telas: cada bloco da nova tela sobe e aparece, um após o outro."""

    MS, STAGGER = 380, 45

    def __init__(self) -> None:
        super().__init__()
        self.pages: list[Page] = []
        self.index = 0
        self._cover = _Cover(self)

    def add(self, page: Page) -> None:
        page.setParent(self)
        page.setVisible(not self.pages)
        self.pages.append(page)
        self._cover.raise_()

    @property
    def current(self) -> Page:
        return self.pages[self.index]

    def resizeEvent(self, _event) -> None:  # noqa: N802
        for page in self.pages:
            page.setGeometry(self.rect())
        self._cover.setGeometry(self.rect())

    def go(self, index: int) -> None:
        if index == self.index:
            return
        old, new = self.pages[self.index], self.pages[index]
        direction = 1 if index > self.index else -1
        self.index = index
        new.setGeometry(self.rect())
        new.show()
        old.hide()
        if Motion.enabled and self.isVisible():
            new.content.layout().activate()
            self._cover.play(new, direction)


class _Cover(QWidget):
    """Desenha fotos dos blocos da tela durante a transição (barato e fluido)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._shots: list[tuple[QPoint, object]] = []
        self._direction = 1
        self._time = Anim(self, ms=1, curve=Q.Linear)
        self.hide()

    def play(self, page: Page, direction: int) -> None:
        self.hide()
        area = page.viewport().rect()
        self._shots = []
        for child in page.content.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            place = QRect(child.mapTo(page.viewport(), QPoint(0, 0)), child.size())
            if child.isVisible() and place.intersects(area):
                self._shots.append((place.topLeft(), self._photo(child)))
        self._direction = direction
        self._total = PageStack.MS + PageStack.STAGGER * max(0, len(self._shots) - 1)
        self._time._driver.setDuration(self._total)
        self._time.jump(0)
        self.show()
        self.raise_()
        self._time.to(1, self.hide)

    @staticmethod
    def _photo(widget: QWidget) -> QPixmap:
        """Foto com fundo transparente (`grab` pintaria um retângulo cinza atrás)."""
        ratio = widget.devicePixelRatioF()
        shot = QPixmap(widget.size() * ratio)
        shot.setDevicePixelRatio(ratio)
        shot.fill(Qt.GlobalColor.transparent)
        widget.render(shot, QPoint(), renderFlags=QWidget.RenderFlag.DrawChildren)
        return shot

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), color("bg"))
        curve = QEasingCurve(Q.OutQuart)
        for i, (place, shot) in enumerate(self._shots):
            local = (self._time.value * self._total - i * PageStack.STAGGER) / PageStack.MS
            eased = curve.valueForProgress(max(0., min(1., local)))
            painter.setOpacity(eased)
            painter.drawPixmap(QPointF(place.x(), place.y() + 22 * self._direction * (1 - eased)), shot)


class Toast(QWidget):
    """Aviso curto no topo da janela."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._text, self._dot = "", "blue"
        self._show = Anim(self, self._place, ms=320, curve=Q.OutBack)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(lambda: self._show.to(0, self.hide))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    @property
    def text(self) -> str:
        return self._text

    def show_text(self, text: str, level: str = "info", ms: int = 2600) -> None:
        self._text = text
        self._dot = {"success": "green", "error": "red", "warning": "vision"}.get(level, "blue")
        limit = max(200, self.parentWidget().width() - 80)
        width = min(limit, QFontMetricsF(font(14, 600)).horizontalAdvance(text) + 54)
        self.setFixedSize(round(width), 40)
        self.show()
        self.raise_()
        self._show.to(1)
        self._timer.start(max(ms, 45 * len(text)))

    def _place(self, value: float) -> None:
        self.move((self.parentWidget().width() - self.width()) // 2, round(12 - 24 * (1 - value)))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setOpacity(max(0., min(1., self._show.value)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("#000000", .18))
        painter.drawRoundedRect(QRectF(1, 3, self.width() - 2, 36), 18, 18)
        painter.setBrush(color("ink"))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), 36), 18, 18)
        painter.setBrush(color(self._dot))
        painter.drawEllipse(QPointF(20, 18), 4, 4)
        painter.setPen(color("bg"))
        text_font = font(14, 600)
        painter.setFont(text_font)
        text = QFontMetricsF(text_font).elidedText(self._text, Qt.TextElideMode.ElideRight, self.width() - 50)
        painter.drawText(QRectF(34, 0, self.width() - 46, 36), Qt.AlignmentFlag.AlignVCenter, text)


class Fader(QWidget):
    """Foto da janela que some aos poucos: suaviza a troca entre escuro e claro."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._shot = window.grab()
        self._left = Anim(self, ms=280, value=1.0)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(window.rect())
        self.show()
        self.raise_()

    def run(self) -> None:
        self._left.to(0, self.deleteLater)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setOpacity(self._left.value)
        painter.drawPixmap(0, 0, self._shot)


# ─────────────────────────────────────────────────────────────
# Painel de diálogo
# ─────────────────────────────────────────────────────────────
class Sheet(QWidget):
    """Painel modal dentro da janela. `done` recebe o resultado, ou None se cancelado."""

    done = Signal(object)

    def __init__(self, window: QWidget, title: str, width: int = 520, subtitle: str = "") -> None:
        super().__init__(window)
        self._window = window
        self._width = width
        self._closing = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.panel = _Panel(self)
        self.heading = label(title, "h2")
        self.body = QVBoxLayout()
        self.body.setSpacing(12)
        self.footer = row(1, spacing=10)
        inner = QWidget()
        inner.setObjectName("plain")
        inner.setLayout(self.body)
        self.body.setContentsMargins(24, 2, 24, 6)
        self._scroll = QScrollArea()
        self._scroll.setObjectName("plain")
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(inner)
        self._inner = inner
        head = row(col(self.heading, spacing=2), Btn(kind="mini", icon="x", tip="Fechar", on_click=self.cancel),
                   margins=(24, 16, 14, 6))
        head.setStretch(0, 1)
        if subtitle:
            head.itemAt(0).layout().addWidget(label(subtitle, "small"))
        self.footer.setContentsMargins(24, 8, 24, 20)
        self.panel.setLayout(col(head, self._scroll, self.footer, spacing=6))
        self._show = Anim(self, self._apply, ms=220)
        inner.installEventFilter(self)
        window.installEventFilter(self)
        self.hide()

    # ── montagem ───────────────────────────────────────────────
    def add(self, *items) -> None:
        for item in items:
            self.body.addWidget(item) if isinstance(item, QWidget) else self.body.addLayout(item)

    def buttons(self, ok: str = "Salvar", cancel: str = "Cancelar", danger: bool = False) -> Btn:
        """Rodapé padrão; o botão principal chama `accept`."""
        if cancel:
            self.footer.addWidget(Btn(cancel, on_click=self.cancel))
        button = Btn(ok, "danger" if danger else "soft", on_click=self.accept)
        if not danger:
            button._colors = lambda: (mix("acc", "acc_h", button._hover.value), color("acc_ink"), None)
        self.footer.addWidget(button)
        return button

    def accept(self) -> None:
        self.close_with(True)

    def cancel(self) -> None:
        self.close_with(None)

    # ── abrir e fechar ─────────────────────────────────────────
    def open(self, on_done: Callable[[object], None] | None = None) -> Sheet:
        if on_done:
            self.done.connect(lambda result: on_done(result) if result is not None else None)
        self._previous_focus = self._window.focusWidget()
        self.setGeometry(self._window.rect())
        self.show()
        self.raise_()
        self._layout_panel()
        self._effect = QGraphicsOpacityEffect(self.panel, opacity=0)
        self.panel.setGraphicsEffect(self._effect)
        self._show.to(1, self._drop_effect)
        first = next((w for w in self._inner.findChildren(QWidget)
                      if w.focusPolicy() & Qt.FocusPolicy.TabFocus and w.isVisibleTo(self)), self)
        first.setFocus()
        return self

    def _drop_effect(self) -> None:
        self.panel.setGraphicsEffect(None)
        self._effect = None

    def close_with(self, result: object) -> None:
        if self._closing:
            return
        self._closing = True
        self._window.removeEventFilter(self)
        self._effect = QGraphicsOpacityEffect(self.panel, opacity=1)
        self.panel.setGraphicsEffect(self._effect)
        self._show.to(0, self._remove)
        if self._previous_focus and isValid(self._previous_focus):   # a lista atrás pode ter sido refeita
            self._previous_focus.setFocus()
        self.done.emit(result)

    def _remove(self) -> None:
        self.hide()
        self.deleteLater()

    def _apply(self, value: float) -> None:
        if getattr(self, "_effect", None):
            self._effect.setOpacity(max(0., min(1., value)))
        self._layout_panel()
        self.update()

    def _layout_panel(self) -> None:
        width = min(self._width, self.width() - 32)
        layout = self.body
        inner_height = (layout.heightForWidth(width) if layout.hasHeightForWidth()
                        else layout.sizeHint().height())
        inner_height = max(inner_height, self._scroll.minimumSizeHint().height())   # texto curto não espreme os botões
        wanted = inner_height + self.panel.layout().sizeHint().height() - self._scroll.sizeHint().height()
        height = min(wanted + 2, self.height() - 32)
        shift = round(16 * (1 - self._show.value))
        self.panel.setGeometry((self.width() - width) // 2, (self.height() - height) // 2 + shift, width, height)

    # ── eventos ────────────────────────────────────────────────
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self._window and event.type() == QEvent.Type.Resize:
            self.setGeometry(self._window.rect())
            self._layout_panel()
        elif obj is self._inner and event.type() == QEvent.Type.LayoutRequest:
            QTimer.singleShot(0, self, self._relayout)   # com `self`, não roda se o painel já sumiu
        return False

    def _relayout(self) -> None:
        if not self._closing:
            self._layout_panel()

    def focusNextPrevChild(self, forward: bool) -> bool:  # noqa: N802
        """Mantém o Tab dentro do painel."""
        chain = [w for w in self.panel.findChildren(QWidget)
                 if w.focusPolicy() & Qt.FocusPolicy.TabFocus and w.isVisible() and w.isEnabled()]
        if not chain:
            return True
        current = self._window.focusWidget()
        place = chain.index(current) if current in chain else (-1 if forward else 0)
        reason = Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason
        chain[(place + (1 if forward else -1)) % len(chain)].setFocus(reason)
        return True

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.accept()
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        event.accept()   # não deixa o clique chegar na janela atrás

    wheelEvent = mouseReleaseEvent = mousePressEvent  # noqa: N815

    def paintEvent(self, _event) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), color("#000000", (.55 if theme.mode == "dark" else .32) * self._show.value))


class _Panel(QWidget):
    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = _painter(self)
        painter.setBrush(color("card"))
        painter.setPen(QPen(color("line2" if theme.mode == "dark" else "line"), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 16, 16)
