"""Tela Celular: conexão, avisos e comandos à distância."""
from __future__ import annotations

from PySide6.QtWidgets import QGridLayout

from core.ntfy_client import Monitor
from studio.dialogs import confirm, item_sheet, qr_sheet
from studio.remote import COMMANDS
from studio.review import missing_uses
from studio.schema import EVENTS, MONITOR_FIELDS, monitor_problem
from studio.widgets import (Btn, Card, Collapse, Empty, Page, PhoneMock, RuleRow, SwitchLine, box, clear, col, label,
                            row)

STATUS = {"fired": "Pronto", "filtered:not_allowed": "Comando desligado: ative na lista abaixo",
          "filtered:empty": ""}


class PhonePage(Page):
    def __init__(self, window) -> None:
        super().__init__("Celular", "Receba avisos e comande o app de longe, sem criar conta.")
        self.window_, self.app = window, window.app
        self._toggling = False
        self.phone = PhoneMock()
        self.on = SwitchLine("Conexão com o celular")
        self.on.changed.connect(self.app.set_phone_on)
        self.state = label("", "small")
        self.qr = Btn("Conectar celular", icon="qr", on_click=self._show_qr)
        self.test = Btn("Enviar um teste", icon="phone", on_click=self.app.test_phone)
        self.renew = Btn("Trocar endereço", icon="refresh", on_click=self._ask_renew,
                         tip="O celular conectado hoje deixa de funcionar")
        connect = Card("", self.on, self.state, row(self.qr, self.test, self.renew, 1, spacing=8))
        self.monitors = col(spacing=8)
        alerts = Card("", row(label("Me avise quando", "h2"), Btn("Novo aviso", icon="plus",
                                                                  on_click=lambda: self._edit(None))), self.monitors)
        alerts.body.itemAt(0).layout().setStretch(0, 1)
        self.left = left = box(col(connect, alerts, self._commands_card(), 1, spacing=14))
        self.stack.addLayout(row(left, col(self.phone, 1), spacing=26))
        self.stack.addStretch(1)
        self.app.phone_changed.connect(self._show)
        self.app.activity.connect(self._note)
        self._show()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # Em janela estreita o desenho do celular ficaria cortado: some e dá lugar aos ajustes
        room = self.viewport().width() - self.left.minimumSizeHint().width()
        self.phone.setVisible(room >= self.phone.width() + 26 + 56)

    def _commands_card(self) -> Collapse:
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(2)
        grid.setContentsMargins(0, 0, 0, 8)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.commands = {}
        for i, (cmd, usage, text) in enumerate(COMMANDS):
            line = SwitchLine(text, hint=usage)
            line.changed.connect(lambda on, c=cmd: self._allow(c, on))
            self.commands[cmd] = line
            grid.addWidget(line, i // 2, i % 2)
        note = label("Quem tiver o seu endereço secreto pode usar os comandos ligados aqui.", "small")
        return Collapse("O que o celular pode mandar fazer", box(col(note, box(grid), spacing=8, margins=(0, 8, 0, 0))))

    def _allow(self, cmd: str, on: bool) -> None:
        allowed = set(self.app.ntfy.get_allowed_cmds())
        allowed.add(cmd) if on else allowed.discard(cmd)
        self.app.ntfy.set_allowed_cmds(allowed)
        self.app.save_phone()

    def _show_qr(self) -> None:
        if not self.app.ntfy.is_running:
            self.app.set_phone_on(True)
        qr_sheet(self.window_)

    def _ask_renew(self) -> None:
        confirm(self.window_, "Trocar o endereço?", "O celular conectado hoje deixa de receber avisos e de mandar "
                "comandos. Você vai precisar ler o código de novo.", "Trocar", self.app.new_pairing)

    # ── avisos ─────────────────────────────────────────────────
    def _save(self, monitors: list[Monitor]) -> None:
        self.app.ntfy.set_monitors(monitors)
        self.app.save_phone()

    def _edit(self, index: int | None) -> None:
        monitors = self.app.ntfy.get_monitors()

        def save(result: Monitor) -> None:
            self._offer_reader(result)
            if index is None:
                self._save([*monitors, result])
            else:
                self._save([result if i == index else m for i, m in enumerate(monitors)])

        item_sheet(self.window_, "Novo aviso" if index is None else "Editar aviso", MONITOR_FIELDS, Monitor,
                   None if index is None else monitors[index], monitor_problem).open(save)

    def _offer_reader(self, monitor: Monitor) -> None:
        if monitor.enabled and missing_uses(self.app.driver, {monitor.trigger_type} & {"image", "text"}):
            self.window_.offer_reader("Este aviso olha o que aparece na tela. Para isso, o app precisa da leitura de tela.")

    def _remove(self, index: int) -> None:
        name = self.app.ntfy.get_monitors()[index].name or "Aviso sem nome"
        confirm(self.window_, f"Remover “{name}”?", "Você deixa de receber este aviso. Não dá para voltar atrás.", "Remover",
                lambda: self._save([m for i, m in enumerate(self.app.ntfy.get_monitors()) if i != index]))

    def _toggle(self, index: int, on: bool) -> None:
        monitors = self.app.ntfy.get_monitors()
        monitors[index].enabled = on
        self._toggling = True
        self._save(monitors)
        self._toggling = False
        self._offer_reader(monitors[index])

    @staticmethod
    def _describe(m: Monitor) -> str:
        what = {"image": "Uma imagem aparecer na tela", "text": f"Aparecer “{m.text_to_find}”",
                "pixel": f"A cor em {m.x}, {m.y} bater", "event": dict(EVENTS).get(m.event_name, m.event_name),
                "var": f"Variável {m.var_name}"}.get(m.trigger_type, "")
        where = [name for on, name in ((m.notify_phone, "celular"), (m.notify_pc, "computador")) if on]
        return f"{what} · avisa no {' e no '.join(where)}" if where else f"{what} · sem aviso"

    # ── exibição ───────────────────────────────────────────────
    def _show(self) -> None:
        if self._toggling:
            return   # a linha já mostra o novo estado, no meio da animação
        ntfy = self.app.ntfy
        self.on.set(ntfy.is_running)
        status = self.app.phone_status
        self.phone.set_connected(status == "connected")
        self.state.setText({"connected": "Conectada.", "connecting": "Conectando… confira a internet se demorar."}.get(
            status, "Desligada. Os avisos no computador também dependem dela."))
        for cmd, line in self.commands.items():
            line.set(cmd in ntfy.get_allowed_cmds())
        clear(self.monitors)
        monitors = ntfy.get_monitors()
        for i, monitor in enumerate(monitors):
            line = RuleRow("", monitor.name or "Aviso sem nome", self._describe(monitor), monitor.enabled,
                           [("edit", "Editar", lambda n=i: self._edit(n)),
                            ("trash", "Remover", lambda n=i: self._remove(n))])
            line.toggled.connect(lambda on, n=i: self._toggle(n, on))
            self.monitors.addWidget(line)
        if not monitors:
            self.monitors.addWidget(Empty("Nenhum aviso ainda", "Exemplo: quando o macro terminar."))

    def _note(self, message: str, status: str) -> None:
        text = STATUS.get(status, "")
        if text:
            self.phone.notify(message[:60], text)
