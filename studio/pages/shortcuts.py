"""Tela Atalhos: siglas que viram texto em qualquer programa."""
from __future__ import annotations

from PySide6.QtWidgets import QLineEdit

from studio.dialogs import HotstringSheet, confirm
from studio.widgets import Btn, Card, Empty, Page, RuleRow, SwitchLine, clear, col, label, row


class ShortcutsPage(Page):
    def __init__(self, window) -> None:
        super().__init__("Atalhos de texto", "Digite uma sigla em qualquer lugar e ela vira o texto completo.")
        self.window_, self.app = window, window.app
        self._toggling = False
        self.on = SwitchLine("Atalhos ligados")
        self.on.changed.connect(self.app.set_hotstrings_on)
        self.fast = SwitchLine("Modo rápido", hint="Troca mais depressa, mas não devolve o que você tinha copiado.")
        self.fast.changed.connect(self.app.set_fast_mode)
        self.trigger, self.text = QLineEdit(), QLineEdit()
        self.trigger.setPlaceholderText(":oi:")
        self.trigger.setAccessibleName("Sigla")
        self.trigger.setFixedWidth(150)
        self.text.setPlaceholderText("Oi, tudo bem? Como posso ajudar?")
        self.text.setAccessibleName("Texto")
        self.trigger.returnPressed.connect(self._create)
        self.text.returnPressed.connect(self._create)
        create = Btn("Criar", icon="plus", on_click=self._create)
        switches = row(self.on, self.fast, spacing=40)
        switches.setStretch(0, 1)
        switches.setStretch(1, 1)
        self.stack.addWidget(Card("", switches))
        self.stack.addWidget(Card("Novo atalho", row(
            col(label("Sigla", "mut"), self.trigger, spacing=6), col(label("Vira", "mut"), self.text, spacing=6),
            col(label(" ", "mut"), create, spacing=6), spacing=12)))
        self.list = col(spacing=8)
        self.stack.addLayout(self.list)
        self.stack.addStretch(1)
        self.app.hotstrings_changed.connect(self._show)
        self.app.prefs_changed.connect(self._show)
        self._show()

    def _items(self) -> list[dict]:
        return self.app.hotstrings.get_all()

    def _create(self) -> None:
        trigger = self.trigger.text().strip()
        if not trigger or not self.text.text():
            self.app.toast.emit("Preencha a sigla e o texto.", "warning")
            return
        if self._save(None, {"trigger": trigger, "expand": self.text.text(), "enabled": True, "force_type": False}):
            self.trigger.clear()
            self.text.clear()
            self.trigger.setFocus()

    def _save(self, index: int | None, item: dict) -> bool:
        items = self._items()
        if any(other["trigger"] == item["trigger"] for i, other in enumerate(items) if i != index):
            self.app.toast.emit(f"Você já tem um atalho {item['trigger']}.", "warning")
            return False
        if index is None:
            items.append(item)
        else:
            items[index] = item
        self.app.save_hotstrings(items)
        if index is None and not self.app.hotstrings.is_running:
            self.app.set_hotstrings_on(True)   # quem cria um atalho quer usá-lo
        return True

    def _edit(self, index: int) -> None:
        items = self._items()
        taken = [item["trigger"] for i, item in enumerate(items) if i != index]
        HotstringSheet(self.window_, items[index], taken).open(lambda item: self._save(index, item))

    def _remove(self, index: int) -> None:
        gone = self._items()[index]
        confirm(self.window_, f"Remover {gone['trigger']}?", "A sigla deixa de virar texto. Não dá para voltar atrás.",
                "Remover", lambda: self.app.save_hotstrings([item for item in self._items() if item is not gone]))

    def _toggle(self, index: int, on: bool) -> None:
        items = self._items()
        items[index] = items[index] | {"enabled": on}
        self._toggling = True
        self.app.save_hotstrings(items)
        self._toggling = False

    def _show(self) -> None:
        if self._toggling:
            return   # a linha já mostra o novo estado, no meio da animação
        self.on.set(self.app.hotstrings.is_running)
        self.fast.set(self.app.prefs.hotstring_fast_mode)
        clear(self.list)
        items = self._items()
        for i, item in enumerate(items):
            text = " ".join(item.get("expand", "").split())
            line = RuleRow(item["trigger"], text[:140] + ("…" if len(text) > 140 else ""),
                           "Digita tecla por tecla" if item.get("force_type") else "", item.get("enabled", True),
                           [("edit", "Editar", lambda n=i: self._edit(n)),
                            ("trash", "Remover", lambda n=i: self._remove(n))])
            line.toggled.connect(lambda on, n=i: self._toggle(n, on))
            self.list.addWidget(line)
        if not items:
            self.list.addWidget(Empty("Nenhum atalho ainda", "Exemplo: :end: vira o seu endereço completo."))
