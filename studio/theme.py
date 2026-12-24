"""Tema da interface: cores dos modos escuro e claro, fonte, ícones e QSS.

Uso: `C["ink"]` devolve a cor do modo atual. `C` é alterado no lugar por
`set_mode`, e quem desenha à mão se atualiza pelo sinal `theme.changed`.
"""
from __future__ import annotations

import os
from functools import lru_cache

from PySide6.QtCore import QByteArray, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from core.paths import PROJECT_ROOT

DARK = {
    "bg": "#151617", "side": "#0e0f10", "card": "#1c1d1f", "field": "#27292c",
    "line": "#292b2e", "line2": "#474a50", "ink": "#f3f3f1", "mut": "#a3a6ab",
    "acc": "#f3f3f1", "acc_ink": "#111111", "acc_h": "#ffffff", "blue": "#4b9df0",
    "thumb": "#3b3e43", "hover": "#34373b", "row_h": "#232527", "off": "#55585e",
    "focus": "#7db8f5", "now": "#1b2a3a", "red": "#cf3636", "red_h": "#e04848",
    "red_text": "#ff8f8a", "green": "#7fd1a5",
    "mouse": "#7db8f5", "keyboard": "#7fd1a5", "vision": "#f2a66f",
    "logic": "#c3a2f0", "wait": "#a9adb5", "variable": "#e3c46b",
    "integration": "#ee9bc4", "fishing": "#6fd0dc", "note": "#a9adb5",
}
LIGHT = {
    "bg": "#ffffff", "side": "#f1f1ef", "card": "#ffffff", "field": "#eeeeec",
    "line": "#e1e1de", "line2": "#a9a9a5", "ink": "#161718", "mut": "#5d6066",
    "acc": "#161718", "acc_ink": "#ffffff", "acc_h": "#2d2f31", "blue": "#1f6fc4",
    "thumb": "#ffffff", "hover": "#e1e1de", "row_h": "#f8f8f7", "off": "#a5a7ab",
    "focus": "#1f6fc4", "now": "#e8f1fb", "red": "#c42f2f", "red_h": "#ab2323",
    "red_text": "#b32626", "green": "#17714a",
    "mouse": "#1c62b0", "keyboard": "#17714a", "vision": "#a64f14",
    "logic": "#6d3fb0", "wait": "#565b66", "variable": "#80600a",
    "integration": "#a83271", "fishing": "#0f6b78", "note": "#565b66",
}

# Desenhos de linha em uma grade de 24x24
ICONS = {
    "click": "M5 3l14 8-6 2-3 6z",
    "type": "M3 6h18v12H3z M7 10h.01 M11 10h.01 M15 10h.01 M8 14h8",
    "macro": "M4 6h10 M4 12h16 M4 18h7 M17 15l4 3-4 3z",
    "bolt": "M13 3L5 14h6l-1 7 8-11h-6z",
    "clock": "M12 7v5l3 2 M12 3a9 9 0 100 18 9 9 0 000-18z",
    "phone": "M7 2h10v20H7z M11 18h2",
    "tune": "M4 7h9 M17 7h3 M15 5v4 M4 17h3 M11 17h9 M9 15v4",
    "image": "M4 5h16v14H4z M4 16l5-5 4 4 3-3 4 4 M15 9h.01",
    "branch": "M6 4v16 M6 9h6a4 4 0 014 4v3 M13 13l3 3 3-3",
    "key": "M4 5h16v14H4z M9 9v6 M15 9l-4 3 4 3",
    "wait": "M7 3h10 M7 21h10 M8 3c0 5 8 5 8 9s-8 4-8 9 M16 3c0 5-8 5-8 9s8 4 8 9",
    "x": "M6 6l12 12 M18 6L6 18",
    "up": "M12 19V6 M6 12l6-6 6 6",
    "down": "M12 5v13 M6 12l6 6 6-6",
    "copy": "M9 9h11v11H9z M5 15H4V4h11v1",
    "chevron": "M6 9l6 6 6-6",
    "plus": "M12 5v14 M5 12h14",
    "undo": "M9 7L4 12l5 5 M4 12h10a6 6 0 016 6",
    "sun": "M12 8a4 4 0 100 8 4 4 0 000-8z M12 2v2 M12 20v2 M4.9 4.9l1.4 1.4 M17.7 17.7l1.4 1.4"
           " M2 12h2 M20 12h2 M4.9 19.1l1.4-1.4 M17.7 6.3l1.4-1.4",
    "moon": "M20 14.5A8 8 0 019.5 4 8 8 0 1020 14.5z",
    "book": "M4 5a2 2 0 012-2h13v16H6a2 2 0 00-2 2z M4 19a2 2 0 012-2h13 M9 7h6",
    "play": "M7 4l12 8-12 8z",
    "pause": "M8 5v14 M16 5v14",
    "step": "M6 5l9 7-9 7z M18 5v14",
    "trash": "M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v5 M14 11v5",
    "edit": "M4 20h4L19 9l-4-4L4 16z M13 7l4 4",
    "folder": "M3 6h6l2 2h10v11H3z",
    "save": "M5 4h11l3 3v13H5z M8 4v5h7V4 M8 20v-6h8v6",
    "target": "M12 5a7 7 0 100 14 7 7 0 000-14z M12 2v5 M12 17v5 M2 12h5 M17 12h5",
    "drop": "M12 3s6 7 6 11a6 6 0 01-12 0c0-4 6-11 6-11z",
    "text": "M5 6V4h14v2 M12 4v16 M9 20h6",
    "globe": "M12 3a9 9 0 100 18 9 9 0 000-18z M3 12h18 M12 3c3 3 3 15 0 18 M12 3c-3 3-3 15 0 18",
    "var": "M8 4c-3 0-2 4-2 6s-2 2-2 2 2 0 2 2-1 6 2 6 M16 4c3 0 2 4 2 6s2 2 2 2-2 0-2 2 1 6-2 6"
           " M10 10l4 4 M14 10l-4 4",
    "clip": "M8 5H5v16h14V5h-3 M8 3h8v4H8z",
    "window": "M3 5h18v14H3z M3 9h18",
    "note": "M5 4h14v11l-5 5H5z M14 20v-5h5",
    "fish": "M3 12c3-5 10-6 14-2l4-3v10l-4-3c-4 4-11 3-14-2z M8 11h.01",
    "search": "M11 4a7 7 0 100 14 7 7 0 000-14z M16 16l5 5",
    "heart": "M12 20S4 15 4 9a4 4 0 018-1 4 4 0 018 1c0 6-8 11-8 11z",
    "eye": "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z M12 9a3 3 0 100 6 3 3 0 000-6z",
    "stop": "M8 3h8l5 5v8l-5 5H8l-5-5V8z",
    "qr": "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h2v2 M20 14v6h-6",
    "check": "M5 12l5 5 9-11",
    "grip": "M9 6h.01 M15 6h.01 M9 12h.01 M15 12h.01 M9 18h.01 M15 18h.01",
    "refresh": "M20 11a8 8 0 00-14-4L4 9 M4 4v5h5 M4 13a8 8 0 0014 4l2-2 M20 20v-5h-5",
}

C: dict[str, str] = dict(DARK)
FAMILY = "Segoe UI"


class _Theme(QObject):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.mode = "dark"

    def set_mode(self, mode: str) -> None:
        self.mode = "light" if mode == "light" else "dark"
        C.update(LIGHT if self.mode == "light" else DARK)
        self.changed.emit()


theme = _Theme()


def color(name: str, alpha: float = 1.0) -> QColor:
    """Cor do tema (ou "#rrggbb") com transparência opcional."""
    result = QColor(C.get(name, name))
    result.setAlphaF(alpha)
    return result


def mix(a: str | QColor, b: str | QColor, t: float) -> QColor:
    """Cor entre `a` (t=0) e `b` (t=1)."""
    qa, qb = (QColor(c) if isinstance(c, QColor) else color(c) for c in (a, b))
    t = max(0.0, min(1.0, t))
    return QColor.fromRgbF(*(
        max(0.0, min(1.0, x + (y - x) * t)) for x, y in zip(qa.getRgbF(), qb.getRgbF())))


def load_fonts() -> None:
    """Registra a fonte Geist que acompanha o app. Sem ela, usa a do Windows."""
    global FAMILY
    folder = os.path.join(PROJECT_ROOT, "assets", "fonts")
    for weight in ("Regular", "Medium", "SemiBold"):
        font_id = QFontDatabase.addApplicationFont(os.path.join(folder, f"Geist-{weight}.ttf"))
        if weight == "Regular" and font_id >= 0:
            FAMILY = QFontDatabase.applicationFontFamilies(font_id)[0]


def font(px: int = 15, weight: int = 400, tabular: bool = False) -> QFont:
    result = QFont()
    result.setFamilies([FAMILY, "Segoe UI"])
    result.setPixelSize(px)
    result.setWeight(QFont.Weight(weight))
    if px >= 20:
        result.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 97)
    if tabular:
        result.setFeature(QFont.Tag("tnum"), 1)
    return result


@lru_cache(maxsize=512)
def _icon_pixmap(name: str, rgba: str, size: int, ratio: float, width: float) -> QPixmap:
    qcolor = QColor(rgba)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{qcolor.name()}" stroke-opacity="{qcolor.alphaF():.3f}" stroke-width="{width}" '
           f'stroke-linecap="round" stroke-linejoin="round"><path d="{ICONS[name]}"/></svg>')
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


def paint_icon(painter: QPainter, name: str, x: float, y: float, qcolor: QColor,
               size: int = 20, width: float = 1.7) -> None:
    ratio = painter.device().devicePixelRatioF()
    pixmap = _icon_pixmap(name, qcolor.name(QColor.NameFormat.HexArgb), size, ratio, width)
    painter.drawPixmap(round(x), round(y), pixmap)


def app_icon() -> QIcon:
    return QIcon(os.path.join(PROJECT_ROOT, "assets", "icon.ico"))


def stylesheet() -> str:
    """QSS dos componentes nativos. O resto é desenhado em widgets.py."""
    return f"""
    * {{ font-family: "{FAMILY}", "Segoe UI"; font-size: 15px; color: {C['ink']}; }}
    QMainWindow, #page {{ background: {C['bg']}; }}
    QScrollArea, #plain {{ background: transparent; border: none; }}
    QLabel {{ background: transparent; }}
    QLabel#h1 {{ font-size: 25px; font-weight: 600; }}
    QLabel#h2 {{ font-weight: 600; }}
    QLabel#count {{ font-size: 30px; font-weight: 600; }}
    QLabel#mut {{ color: {C['mut']}; }}
    QLabel#small {{ color: {C['mut']}; font-size: 13px; }}
    QLabel#error {{ color: {C['red_text']}; font-size: 14px; }}
    QLabel#code {{ background: {C['field']}; border-radius: 8px; padding: 10px 12px; }}
    QLineEdit, QPlainTextEdit, QTimeEdit, QDateEdit {{
        background: {C['field']}; border: 1px solid transparent; border-radius: 10px;
        padding: 9px 12px; selection-background-color: {C['blue']}; selection-color: #ffffff; }}
    QLineEdit:hover, QPlainTextEdit:hover, QTimeEdit:hover, QDateEdit:hover {{ background: {C['hover']}; }}
    QLineEdit:focus, QPlainTextEdit:focus, QTimeEdit:focus, QDateEdit:focus {{
        border-color: {C['focus']}; background: {C['field']}; }}
    QLineEdit:disabled {{ color: {C['mut']}; }}
    QTimeEdit::up-button, QTimeEdit::down-button,
    QDateEdit::up-button, QDateEdit::down-button {{ width: 0; }}
    QComboBox {{ background: transparent; border: none; padding: 9px 34px 9px 12px; }}
    QComboBox::drop-down {{ border: none; width: 0; }}
    QComboBox QAbstractItemView {{ background: {C['card']}; border: 1px solid {C['line2']};
        padding: 4px; outline: none; selection-background-color: {C['field']};
        selection-color: {C['ink']}; }}
    QComboBox QAbstractItemView::item {{ min-height: 32px; padding: 0 8px; }}
    QProgressBar {{ background: {C['field']}; border: none; border-radius: 3px; }}
    QProgressBar::chunk {{ background: {C['acc']}; border-radius: 3px; }}
    QMenu {{ background: {C['card']}; border: 1px solid {C['line2']}; padding: 6px; }}
    QMenu::item {{ padding: 8px 18px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {C['field']}; }}
    QMenu::separator {{ height: 1px; background: {C['line']}; margin: 6px 4px; }}
    QToolTip {{ background: {C['ink']}; color: {C['bg']}; border: none; padding: 6px 9px; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {C['line2']}; border-radius: 3px;
        min-height: 36px; margin: 2px 2px 2px 4px; }}
    QScrollBar::handle:vertical:hover {{ background: {C['off']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QScrollBar:horizontal {{ height: 0; }}
    """
