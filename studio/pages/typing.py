"""Tela Digitar: texto, repetição e prévia."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QPlainTextEdit

from core.engine import _KEY_TOKEN_MAP
from studio.controller import number
from studio.widgets import Btn, Card, NumField, Page, Segmented, SwitchLine, box, col, label, row

TOKENS = [("{ENTER}", "Enter"), ("{TAB}", "Tab"), ("{UP}", "↑"), ("{DOWN}", "↓"), ("{LEFT}", "←"), ("{RIGHT}", "→"),
          ("{BACKSPACE}", "Apagar"), ("{ESCAPE}", "Esc"), ("{F1}", "F1"), ("{F12}", "F12")]
_SHOWN = {token[1:-1]: text for token, text in TOKENS}
PREVIEW_MAX = 400


def preview(text: str, enter_at_end: bool) -> str:
    """O texto como vai sair, com as teclas especiais entre colchetes."""
    if not text:
        return "Escreva algo para ver como vai sair."
    def show(match) -> str:
        name = match[1].upper()
        if match[0].upper() not in _KEY_TOKEN_MAP:
            return match[0]                # o motor escreve como está
        return "[Enter]\n" if name == "ENTER" else f"[{_SHOWN.get(name, name)}]"

    shown = re.sub(r"\{(\w+)\}", show, text)
    cut = shown[:PREVIEW_MAX] + ("…" if len(shown) > PREVIEW_MAX else "")
    return cut.rstrip("\n") + (" [Enter]" if enter_at_end else "")


class TypingPage(Page):
    def __init__(self, window) -> None:
        super().__init__("Digitar sozinho", "Escreva uma vez e o app repete por você.")
        self.app = window.app
        self.stack.addLayout(row(box(col(self._text_card(), self._how_card(), 1, spacing=14)), self._live_card(),
                                 spacing=18))
        columns = self.stack.itemAt(1).layout()
        columns.setStretch(0, 115)
        columns.setStretch(1, 100)
        columns.setAlignment(self.live, Qt.AlignmentFlag.AlignTop)
        self.stack.addStretch(1)
        self.app.script_changed.connect(self._fill)
        self.app.running_changed.connect(self._show_state)
        self.app.prefs_changed.connect(self._show_state)
        self.app.typing_status.connect(self.status_text)
        self._fill()
        self._show_state()

    # ── montagem ───────────────────────────────────────────────
    def _text_card(self) -> Card:
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Escreva aqui o texto…")
        self.text.setAccessibleName("Texto")
        self.text.setTabChangesFocus(True)
        self.text.setMinimumHeight(150)
        self.text.textChanged.connect(self._typed)
        chips = [Btn(text, "chip", tip=f"Apertar {text}", on_click=lambda t=token: self._insert(t))
                 for token, text in TOKENS]
        load = Btn("Abrir .txt", icon="folder", on_click=self._open)
        card = Card("", row(label("Texto", "h2"), 1, load), self.text,
                    label("Teclas especiais", "small"),
                    row(*chips[:7], 1, spacing=6), row(*chips[7:], 1, spacing=6))
        return card

    def _how_card(self) -> Card:
        self.repeat = Segmented([("infinite", "Até eu parar"), ("count", "Quantidade")], name="Repetir")
        self.repeat.changed.connect(self._pick_repeat)
        self.count = NumField("10", 1, 9_999_999, "vezes", width=110, name="Repetições")
        self.count.changed.connect(lambda v: self._set("type_rep_count", v))
        self.paste = SwitchLine("Colar de uma vez", hint="Mais rápido. Desligue para jogos, que só aceitam tecla por tecla.")
        self.paste.changed.connect(lambda on: self._set("type_paste", on))
        self.enter = SwitchLine("Apertar Enter no fim", hint="Envia a mensagem em chats.")
        self.enter.changed.connect(lambda on: self._set("type_enter", on))
        self.fastest = NumField("50", 0, 3_600_000, "a", width=84, name="Intervalo mínimo")
        self.slowest = NumField("", 0, 3_600_000, "ms", width=84, allow_empty=True, name="Intervalo máximo")
        self.fastest.changed.connect(lambda v: self._set("type_interval", v))
        self.slowest.changed.connect(lambda v: self._set("type_interval_max", v))
        self.delay = NumField("3", 0, 3600, "segundos", width=84, name="Espera antes de começar")
        self.delay.changed.connect(lambda v: self._set("type_delay", v))
        return Card("Como digitar", self.repeat, self.count, self.paste, self.enter,
                    col(label("Intervalo entre teclas ou repetições", "mut"),
                        row(self.fastest, self.slowest, spacing=0), label(
                            "Com dois valores, o app sorteia entre eles.", "small"), spacing=6),
                    col(label("Esperar antes de começar", "mut"), self.delay,
                        label("Tempo para você clicar no lugar onde o texto vai entrar.", "small"), spacing=6))

    def _live_card(self) -> Card:
        self.preview = label("")
        self.preview.setMinimumHeight(150)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.status = label("", "small")
        self.start = Btn("Começar", "primary", on_click=self.app.type_button)
        self.live = Card("Como vai sair", self.preview, 1, self.status, self.start, fill="side", spacing=14)
        self.live.setMinimumHeight(500)
        return self.live

    # ── mudanças ───────────────────────────────────────────────
    def _set(self, name: str, value) -> None:
        setattr(self.app.script, name, value)
        self._show_preview()

    def _typed(self) -> None:
        if self.text.toPlainText() != self.app.script.type_text:
            self._set("type_text", self.text.toPlainText())

    def _insert(self, token: str) -> None:
        self.text.insertPlainText(token)
        self.text.setFocus()

    def _pick_repeat(self, mode: str) -> None:
        self._set("type_rep_mode", mode)
        self.count.setVisible(mode == "count")

    def _open(self) -> None:
        path, _kind = QFileDialog.getOpenFileName(self, "Abrir texto", "", "Textos (*.txt)")
        if path:
            self.load_text(path)

    def load_text(self, path: str) -> None:
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                with open(path, encoding=encoding) as f:
                    self.text.setPlainText(f.read().rstrip("\n"))
                return
            except UnicodeDecodeError:
                continue
            except OSError:
                break
        self.app.toast.emit("Este arquivo não pôde ser aberto.", "error")

    # ── exibição ───────────────────────────────────────────────
    def _fill(self) -> None:
        s = self.app.script
        if self.text.toPlainText() != s.type_text:
            self.text.setPlainText(s.type_text)
        self.repeat.set(s.type_rep_mode)
        self.count.set(s.type_rep_count)
        self.count.setVisible(s.type_rep_mode == "count")
        self.paste.set(s.type_paste)
        self.enter.set(s.type_enter)
        self.fastest.set(s.type_interval)
        self.slowest.set(s.type_interval_max)
        self.delay.set(int(number(s.type_delay, float)))
        self._show_preview()

    def _show_preview(self) -> None:
        self.preview.setText(preview(self.app.script.type_text, bool(self.app.script.type_enter)))

    def status_text(self, text: str) -> None:
        self.status.setText(text if self.app.typing else "")

    def _show_state(self) -> None:
        on = self.app.typing
        self.start.set_look("Parar" if on else "Começar", key=self.app.prefs.hk_key.upper(), danger=on)
        self.status.setText("Clique onde o texto deve entrar." if on else "")
