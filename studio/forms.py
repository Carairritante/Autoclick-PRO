"""Monta na tela os campos descritos em schema.py e mantém os valores em dia."""
from __future__ import annotations

import base64
import os
import threading
from collections.abc import Callable

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QCompleter, QFileDialog, QLineEdit, QPlainTextEdit, QWidget

from studio.schema import COMMON_KEYS, Field, Values, fix_choice
from studio.theme import color, font
from studio.widgets import Btn, Collapse, NumField, Segmented, Select, SwitchLine, box, col, label, row, rounded


class Form(QWidget):
    """Campos de um painel. `values` sempre tem o que está na tela."""

    changed = Signal()

    def __init__(self, schema: list[Field], values: Values, window) -> None:
        super().__init__()
        self.schema, self.values, self.window_ = schema, values, window
        self.app = window.app
        self._blocks: list[tuple[Field, QWidget, _Control]] = []
        main = [self._block(f) for f in schema if not f.extra]
        extra = [self._block(f) for f in schema if f.extra]
        layout = col(*main, spacing=14)
        self.more: Collapse | None = None
        if extra:
            self.more = Collapse("Mais opções", box(col(*extra, spacing=14, margins=(0, 8, 0, 8))))
            layout.addWidget(self.more)
        self.setLayout(layout)
        self.refresh()

    def _block(self, f: Field) -> QWidget:
        control = CONTROLS[f.kind](f, self)
        items = [] if isinstance(control, _Bool) or not f.label else [label(f.label, "mut")]
        items.append(control)
        if f.help and not isinstance(control, _Bool):
            items.append(label(f.help, "small"))
        block = box(col(*items, spacing=6))
        self._blocks.append((f, block, control))
        return block

    def put(self, **values) -> None:
        """Muda valores e atualiza a tela."""
        self.values.update(values)
        self.refresh()
        self.changed.emit()

    def refresh(self) -> None:
        for f, block, control in self._blocks:
            visible = f.visible(self.values)
            block.setVisible(visible)
            if visible:
                fix_choice(f, self.values)
                control.load()
        if self.more:
            self.more.refresh()


class _Control(QWidget):
    """Base dos campos: `load` mostra o valor atual."""

    def __init__(self, f: Field, form: Form) -> None:
        super().__init__()
        self.f, self.form = f, form
        self.name = f.names[0]
        self.build()

    def build(self) -> None:
        raise NotImplementedError

    def load(self) -> None:
        raise NotImplementedError

    @property
    def value(self):
        return self.form.values.get(self.name)

    def quiet(self, value, name: str = "") -> None:
        """Guarda o que foi digitado sem redesenhar o próprio campo."""
        self.form.values[name or self.name] = value
        self.form.changed.emit()


class _Number(_Control):
    def build(self) -> None:
        low, high = int(self.f.low), int(self.f.high)
        self.field = NumField("0", low, high, self.f.unit, width=110, name=self.f.label)
        self.field.changed.connect(self.quiet)
        self.setLayout(row(self.field))

    def load(self) -> None:
        self.field.set(self.value)


class _Percent(_Number):
    def load(self) -> None:
        self.field.set(round(float(self.value) * 100))

    def quiet(self, value, name: str = "") -> None:
        super().quiet(int(value or 0) / 100, name)


class _Line(_Control):
    def build(self) -> None:
        self.field = QLineEdit()
        self.field.setAccessibleName(self.f.label)
        if self.name == "http_auth_value":
            self.field.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.field.textEdited.connect(self.quiet)
        self.setLayout(row(self.field, *self.extras(), spacing=8))

    def extras(self) -> list[QWidget]:
        return []

    def load(self) -> None:
        text = "" if self.value is None else str(self.value)
        if text != self.field.text():
            self.field.setText(text)


class _Key(_Line):
    def extras(self) -> list[QWidget]:
        self.field.setCompleter(QCompleter(COMMON_KEYS, self))
        self.field.completer().activated.connect(self.quiet)
        self.detect = Btn("Detectar", on_click=self._listen, tip="Aperte a tecla ou a combinação em vez de escrever")
        self._listening = False
        self.form.app.listening_changed.connect(self._listening_changed)
        return [self.detect]

    def _listen(self) -> None:
        if self._listening:
            self.form.app.cancel_listen()          # segundo clique desiste
            return
        self.form.app.listen_key(lambda key: self.form.put(**{self.name: key}))
        self._set_listening(True)

    def _listening_changed(self, on: bool) -> None:
        if not on:
            self._set_listening(False)

    def _set_listening(self, on: bool) -> None:
        self._listening = on
        self.detect.set_look("Aperte a tecla…" if on else "Detectar")

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if self._listening:
            self.form.app.cancel_listen()          # painel fechado: a próxima tecla não é mais para ele


class _Window(_Line):
    def extras(self) -> list[QWidget]:
        return [Btn("Escolher janela", icon="window", on_click=self._pick)]

    def _pick(self) -> None:
        self.form.window_.pick_window(lambda _hwnd, title: self.form.put(**{self.name: title}))


class _Long(_Control):
    def build(self) -> None:
        self.field = QPlainTextEdit()
        self.field.setAccessibleName(self.f.label)
        self.field.setTabChangesFocus(True)
        self.field.setFixedHeight(96)
        self.field.textChanged.connect(self._typed)
        self.setLayout(row(self.field))

    def _typed(self) -> None:
        if self.field.toPlainText() != (self.value or ""):
            self.quiet(self.field.toPlainText())

    def load(self) -> None:
        if self.field.toPlainText() != (self.value or ""):
            self.field.setPlainText(self.value or "")


class _Bool(_Control):
    def build(self) -> None:
        self.field = SwitchLine(self.f.label, hint=self.f.help)
        self.field.changed.connect(lambda on: self.form.put(**{self.name: on}))
        self.setLayout(row(self.field))

    def load(self) -> None:
        self.field.set(bool(self.value))


class _Choice(_Control):
    WIDGET = Select

    def build(self) -> None:
        self.field = self.WIDGET(self.f.options, name=self.f.label)
        self.field.changed.connect(lambda key: self.form.put(**{self.name: key}))
        self.setLayout(row(self.field))

    def load(self) -> None:
        self.field.set(self.value)


class _Segment(_Choice):
    WIDGET = Segmented


class _Pos(_Control):
    def build(self) -> None:
        self.x, self.y = (NumField("", -99_999, 99_999, width=76, allow_empty=True, name=f"{self.f.label} {axis}")
                          for axis in "XY")
        for field, name in zip((self.x, self.y), self.f.names):
            field.changed.connect(lambda text, n=name: self.quiet(text if text.strip("-") else None, n))
            field.layout().takeAt(field.layout().count() - 1)
        self.setLayout(row(self.x, self.y, *_screen_buttons(self._picked, self.form.window_), 1, spacing=8))

    def _picked(self, got) -> None:
        self.form.put(**dict(zip(self.f.names, (got.x, got.y))))

    def load(self) -> None:
        for field, name in zip((self.x, self.y), self.f.names):
            value = self.form.values.get(name)
            field.set("" if value is None else value)


def _screen_buttons(done: Callable, window) -> list[Btn]:
    return [Btn("Marcar na tela", icon="target", on_click=lambda: window.capture.point(done)),
            Btn("Em 3 s", icon="wait", on_click=lambda: window.capture.after_countdown(done),
                tip="Usa o lugar onde o mouse estiver daqui a 3 segundos")]


class _Swatch(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.rgb: list | None = None
        self.setFixedSize(108, 42)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("field"))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)
        text = "nenhuma"
        if self.rgb:
            text = "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(c))) for c in self.rgb))
            painter.setBrush(color(text))
            painter.setPen(color("line2"))
            painter.drawRoundedRect(QRectF(10, 11, 20, 20), 5, 5)
        painter.setPen(color("ink" if self.rgb else "mut"))
        painter.setFont(font(13, 500))
        painter.drawText(self.rect().adjusted(38 if self.rgb else 14, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text)


class _Color(_Control):
    def build(self) -> None:
        self.swatch = _Swatch()
        self.setLayout(row(self.swatch, *_screen_buttons(self._picked, self.form.window_), 1, spacing=8))

    def _picked(self, got) -> None:
        place = {"x": got.x, "y": got.y} if self.f.with_pos else {}
        self.form.put(**{self.name: got.rgb}, **place)

    def load(self) -> None:
        self.swatch.rgb = self.value
        self.swatch.update()


class _Thumb(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._shot = QPixmap()
        self.setFixedSize(132, 84)

    def show_png(self, data: str | None) -> None:
        self._shot = QPixmap()
        if data:
            self._shot.loadFromData(base64.b64decode(data))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("field"))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)
        if self._shot.isNull():
            painter.setPen(color("mut"))
            painter.setFont(font(13))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "sem imagem")
            return
        limit = QSize(self.width() - 16, self.height() - 16)
        size = self._shot.size()
        if size.width() > limit.width() or size.height() > limit.height():
            size = size.scaled(limit, Qt.AspectRatioMode.KeepAspectRatio)
        area = QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2,
                      size.width(), size.height())
        painter.setClipPath(rounded(area, 4))
        painter.drawPixmap(area.toRect(), self._shot)


class _Image(_Control):
    def build(self) -> None:
        self.thumb = _Thumb()
        self.setLayout(row(self.thumb, col(
            Btn("Recortar da tela", icon="image",
                on_click=lambda: self.form.window_.capture.region(lambda got: self.form.put(**{self.name: got.png}))),
            Btn("Abrir arquivo", icon="folder", on_click=self._open), spacing=6), 1))

    def _open(self) -> None:
        path, _kind = QFileDialog.getOpenFileName(self, "Escolher imagem", "", "Imagens (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        shot = QPixmap(path)
        if shot.isNull():
            self.form.app.toast.emit("Esta imagem não pôde ser aberta.", "error")
            return
        from PySide6.QtCore import QBuffer, QByteArray
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        shot.save(buffer, "PNG")
        self.form.put(**{self.name: base64.b64encode(bytes(data)).decode("ascii")})

    def load(self) -> None:
        self.thumb.show_png(self.value)


class _Region(_Control):
    def build(self) -> None:
        self.info = label("", "", wrap=False)
        items = [self.info, Btn("Selecionar na tela", icon="target", on_click=self._pick)]
        reads_text = "ocr_var" in [name for f in self.form.schema for name in f.names]
        if reads_text:
            items.append(Btn("Testar leitura", icon="eye", on_click=self._test))
        self.result = label("", "small")
        self.result.hide()
        self.setLayout(col(row(*items, 1, spacing=8), self.result, spacing=6))

    def _pick(self) -> None:
        self.form.window_.capture.region(
            lambda got: self.form.put(**dict(zip(self.f.names, (got.x, got.y, got.w, got.h)))))

    def load(self) -> None:
        x, y, w, h = (int(self.form.values.get(name) or 0) for name in self.f.names)
        self.info.setText(f"{w} × {h} em {x}, {y}" if w and h else "Nenhuma")

    def _test(self) -> None:
        x, y, w, h = (int(self.form.values.get(name) or 0) for name in self.f.names)
        driver, values = self.form.app.driver, self.form.values
        self.result.show()
        if not (w and h):
            self.result.setText("Selecione a região primeiro.")
            return
        if not driver.has_tesseract():
            offered = self.form.window_.offer_reader("Para testar, o app precisa da leitura de tela.")
            self.result.setText("Falta baixar a leitura de tela." if offered else
                                "O Tesseract OCR não está instalado: github.com/UB-Mannheim/tesseract/wiki")
            return
        self.result.setText("Lendo…")

        def read() -> None:
            text = driver.run_ocr(driver.capture_region(x, y, w, h), values.get("ocr_lang") or "eng",
                                  values.get("ocr_whitelist") or "")
            self.form.app.post(lambda: self._show(text))

        threading.Thread(target=read, daemon=True).start()

    def _show(self, text: str) -> None:
        try:
            self.result.setText(f"Resultado: {text[:200]}" if text else "Nenhum texto encontrado.")
        except RuntimeError:
            pass   # o painel fechou antes da leitura terminar


class _Macro(_Control):
    """Perfil salvo ou arquivo .json."""

    def build(self) -> None:
        self.kind = Segmented([("slot", "Perfil salvo"), ("file", "Arquivo")], name="Origem do macro")
        self.kind.changed.connect(self._switch)
        app = self.form.app
        self.slots = Select([(str(n), app.slot_label(n) + ("" if app.slot_used(n) else " (vazio)")) for n in (1, 2, 3)], name="Perfil")
        self.slots.changed.connect(lambda slot: self.form.put(**{self.f.names[1]: slot}))
        self.file = Btn("Escolher arquivo", icon="folder", on_click=self._open)
        self.setLayout(col(self.kind, self.slots, self.file, spacing=8))

    def _switch(self, kind: str) -> None:
        self.form.put(**dict(zip(self.f.names, (kind, "1" if kind == "slot" else ""))))

    def _open(self) -> None:
        path, _kind = QFileDialog.getOpenFileName(self, "Escolher macro", "", "Macros (*.json)")
        if path:
            self.form.put(**{self.f.names[1]: path})

    def load(self) -> None:
        kind, target = (self.form.values.get(name) for name in self.f.names)
        self.kind.set(kind)
        self.slots.setVisible(kind == "slot")
        self.file.setVisible(kind != "slot")
        if kind == "slot":
            self.slots.set(target)
        else:
            self.file.set_look(os.path.basename(target) if target else "Escolher arquivo")


class _Target(_Control):
    def build(self) -> None:
        self.button = Btn("Escolher destino", icon="window", on_click=self._pick)
        self.setLayout(row(self.button, 1))

    def _pick(self) -> None:
        from studio.dialogs import TargetSheet
        TargetSheet(self.form.window_, self.value or "").open(lambda tid: self.form.put(**{self.name: tid}))

    def load(self) -> None:
        target = self.form.app.targets.get_by_id(self.value or "")
        self.button.set_look(target.name if target else "Escolher destino")


class _Hwnd(_Control):
    """Janela aberta agora: guarda o identificador e o título."""

    def build(self) -> None:
        self.button = Btn("Escolher janela", icon="window", on_click=lambda: self.form.window_.pick_window(self._put))
        self.clear = Btn(kind="mini", icon="x", tip="Voltar para a tela inteira", on_click=lambda: self._put(0, ""))
        self.setLayout(row(self.button, self.clear, 1, spacing=4))

    def _put(self, hwnd: int, title: str) -> None:
        self.form.put(**dict(zip(self.f.names, (hwnd, title))))

    def load(self) -> None:
        title = self.form.values.get(self.f.names[1]) or ""
        chosen = bool(self.value)
        self.button.set_look((title[:36] + "…" if len(title) > 36 else title) if chosen else "Escolher janela")
        self.clear.setVisible(chosen)


CONTROLS = {
    "int": _Number, "float": _Line, "percent": _Percent, "line": _Line, "long": _Long, "bool": _Bool,
    "choice": _Choice, "segment": _Segment, "key": _Key, "pos": _Pos, "color": _Color, "image": _Image,
    "region": _Region, "window": _Window, "macro": _Macro, "target": _Target, "hwnd": _Hwnd,
}
