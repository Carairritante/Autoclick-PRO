"""Tela Agenda: macros que rodam na hora marcada."""
from __future__ import annotations

import os
from datetime import date

from core.scheduler import ScheduleRule
from studio.dialogs import WEEKDAYS, ScheduleSheet, confirm
from studio.widgets import Btn, Empty, Page, RuleRow, clear, col, label


def when(rule: ScheduleRule) -> str:
    if rule.freq == "daily":
        return "Todo dia"
    if rule.freq == "once":
        try:
            return date.fromisoformat(rule.date).strftime("Só em %d/%m/%Y")
        except ValueError:
            return "Uma vez"
    days = sorted(rule.weekdays)
    if days == [0, 1, 2, 3, 4]:
        return "De segunda a sexta"
    return ", ".join(WEEKDAYS[d] for d in days if 0 <= d < 7)


class SchedulePage(Page):
    def __init__(self, window) -> None:
        super().__init__("Agenda", "O app executa o macro na hora marcada, com o computador ligado e o app aberto.")
        self.window_, self.app = window, window.app
        self._toggling = False
        self.head.addWidget(Btn("Novo horário", icon="plus", on_click=lambda: self._edit(None)))
        self.list = col(spacing=8)
        self.stack.addLayout(self.list)
        self.stack.addWidget(label("O app pode ficar escondido perto do relógio do Windows.", "small"))
        self.stack.addStretch(1)
        self.app.schedule_changed.connect(self._show)
        self.app.prefs_changed.connect(self._show)     # os nomes dos perfis podem mudar
        self._show()

    def _edit(self, rule: ScheduleRule | None) -> None:
        ScheduleSheet(self.window_, rule).open(self._save)

    def _save(self, rule: ScheduleRule) -> None:
        self.app.save_rule(rule)
        if self._is_empty(rule):
            self.app.toast.emit(f"{self._macro_name(rule)} está vazio. Salve um macro nele em Ajustes antes das "
                                f"{rule.time}.", "warning")

    def _is_empty(self, rule: ScheduleRule) -> bool:
        return rule.macro_kind == "slot" and not self.app.slot_used(int(rule.macro_target or 1))

    def _remove(self, rule: ScheduleRule) -> None:
        confirm(self.window_, "Remover este horário?", f"“{rule.name or rule.time}” não vai mais rodar.", "Remover",
                lambda: self.app.remove_rule(rule.id))

    def _toggle(self, rule: ScheduleRule) -> None:
        self._toggling = True
        self.app.toggle_rule(rule.id)
        self._toggling = False

    def _macro_name(self, rule: ScheduleRule) -> str:
        if rule.macro_kind == "slot" and rule.macro_target in ("1", "2", "3"):
            return self.app.slot_label(int(rule.macro_target))
        return os.path.basename(rule.macro_target)

    def _show(self) -> None:
        if self._toggling:
            return   # a linha já mostra o novo estado, no meio da animação
        clear(self.list)
        rules = sorted(self.app.scheduler.get_all(), key=lambda r: r.time)
        for rule in rules:
            line = RuleRow(rule.time, rule.name or self._macro_name(rule), f"{when(rule)} · {self._macro_name(rule)}" + (" (vazio)" if self._is_empty(rule) else ""),
                           rule.enabled, [("play", "Executar agora", lambda r=rule: self.app.fire_rule(r)),
                                          ("edit", "Editar", lambda r=rule: self._edit(r)),
                                          ("trash", "Remover", lambda r=rule: self._remove(r))], big=True)
            line.toggled.connect(lambda _on, r=rule: self._toggle(r))
            self.list.addWidget(line)
        if not rules:
            self.list.addWidget(Empty("Nada marcado", "Exemplo: todo dia às 19:00, coletar a recompensa do jogo."))
