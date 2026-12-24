"""Tela Ajustes: aparência, teclas, perfis, extras e sobre."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QFileDialog, QLineEdit

from core import paths, screen_reader
from core.version import VERSION
from studio.controller import HOTKEYS
from studio.dialogs import confirm, message, pix_sheet
from studio.theme import theme
from studio.widgets import Btn, Card, KeyCap, Page, Segmented, SwitchLine, box, col, label, row

SITE = "github.com/Carairritante/Autoclick-PRO"


class SettingsPage(Page):
    def __init__(self, window) -> None:
        super().__init__("Ajustes", "Deixe o app do seu jeito.")
        self.window_, self.app = window, window.app
        left = box(col(self._look_card(), self._keys_card(), 1, spacing=14))
        right = box(col(self._profiles_card(), self._extras_card(), self._reader_card(), self._about_card(), 1, spacing=14))
        columns = row(left, right, spacing=18)
        columns.setStretch(0, 1)
        columns.setStretch(1, 1)
        self.stack.addLayout(columns)
        self.stack.addStretch(1)
        self.app.prefs_changed.connect(self._show)
        self.app.listening_changed.connect(self._stop_waiting)
        self.app.update_changed.connect(self._show_update)
        self.app.reader_changed.connect(self._show_reader)
        theme.changed.connect(self._show_mode)
        self._show()

    # ── montagem ───────────────────────────────────────────────
    def _look_card(self) -> Card:
        self.mode = Segmented([("dark", "Escuro"), ("light", "Claro")], theme.mode, "Aparência")
        self.mode.changed.connect(self.window_.set_theme)
        self.sound = SwitchLine("Som a cada clique", hint="Com 50 ms ou mais entre os cliques.")
        self.sound.changed.connect(self._set_sound)
        return Card("Aparência e som", self.mode, self.sound)

    def _keys_card(self) -> Card:
        self.keys: dict[str, KeyCap] = {}
        lines = []
        for name, text in HOTKEYS:
            cap = KeyCap("")
            cap.setAccessibleName(f"Tecla para {text}")
            cap.clicked.connect(lambda _c=False, n=name: self._listen(n))
            self.keys[name] = cap
            line = row(label(text), cap)
            line.setStretch(0, 1)
            lines.append(line)
        return Card("Teclas", label("Funcionam em qualquer programa. Clique em uma para trocar. Esc desiste e Delete deixa sem tecla.", "small"), *lines)

    def _profiles_card(self) -> Card:
        self.names: list[QLineEdit] = []
        lines = []
        for slot in (1, 2, 3):
            name = QLineEdit()
            name.setPlaceholderText(f"Perfil {slot}")
            name.setAccessibleName(f"Nome do perfil {slot}")
            name.setMaxLength(40)
            name.textEdited.connect(lambda text, n=slot: self._rename(n, text))
            name.editingFinished.connect(lambda n=slot: self.app.rename_slot(n))
            self.names.append(name)
            lines.append(row(name, Btn("Abrir", on_click=lambda n=slot: self._ask_load(n)),
                             Btn("Salvar", on_click=lambda n=slot: self._ask_save(n)), spacing=8))
        return Card("Perfis", label("Guardam os cliques, o texto e o macro. A agenda e o celular usam estes três.",
                                    "small"), *lines,
                    row(Btn("Abrir arquivo", icon="folder", on_click=self._open_file),
                        Btn("Salvar como", icon="save", on_click=self._save_file), 1, spacing=8))

    def _extras_card(self) -> Card:
        self.roblox = SwitchLine("Abrir vários Roblox ao mesmo tempo",
                                 hint="Ligue antes de abrir o jogo e deixe este app aberto.")
        self.roblox.changed.connect(self.app.set_multi_roblox)
        return Card("Extras", self.roblox, Btn("Ver exemplos prontos", icon="book",
                                               on_click=self.window_.open_gallery))

    def _reader_card(self) -> Card:
        self.reader_state = label("", "small")
        self.reader_get = Btn("Baixar", icon="down", on_click=self.window_.offer_reader)
        return Card("Leitura de tela", self.reader_state, row(self.reader_get, 1))

    def _about_card(self) -> Card:
        self.updates = SwitchLine("Avisar quando sair versão nova")
        self.updates.changed.connect(lambda on: setattr(self.app.prefs, "check_updates", on))
        self.look = Btn("Procurar atualização", icon="down", on_click=self._look_for_updates)
        return Card("Sobre", label(f"Versão {VERSION}. Grátis e de código aberto, com licença AGPL-3.0.", "mut"),
                    label(SITE, "small"), self.updates, row(self.look, 1),
                    row(Btn("Apoiar com PIX", icon="heart", on_click=lambda: pix_sheet(self.window_)),
                        Btn("Desinstalar", icon="trash", on_click=self._ask_uninstall), 1, spacing=8))

    # ── ações ──────────────────────────────────────────────────
    def _look_for_updates(self) -> None:
        if self.app.release:
            self.window_.ask_update()
        else:
            self.app.look_for_updates(asked=True)

    def _set_sound(self, on: bool) -> None:
        self.app.prefs.sound = on
        if on:
            self.app.play_tick()

    def _listen(self, name: str) -> None:
        if self.keys[name].waiting:
            self.app.cancel_listen()               # segundo clique desiste
            return

        def heard(key: str) -> None:
            if key == "delete" and name == "hk_stop":
                self.app.toast.emit("“Parar tudo” precisa de uma tecla.", "warning")
            elif key != "esc":
                self.app.set_hotkey(name, "" if key == "delete" else key)

        self.app.listen_key(heard)
        self.keys[name].set_waiting(True)

    def _stop_waiting(self, listening: bool) -> None:
        if not listening:
            for cap in self.keys.values():
                cap.set_waiting(False)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        if any(cap.waiting for cap in self.keys.values()):
            self.app.cancel_listen()               # saiu da tela: a próxima tecla não é mais para cá

    def _rename(self, slot: int, text: str) -> None:
        self.app.slot_names[slot - 1] = text.strip()

    def _ask_load(self, slot: int) -> None:
        if self.app.slot_used(slot):
            self._ask_replace(self.app.slot_label(slot), lambda: self.app.load_slot(slot))
        else:
            self.app.load_slot(slot)       # só avisa que está vazio

    def _ask_replace(self, name: str, load) -> None:
        s = self.app.script
        if self.app.steps or s.type_text or s.seq_positions:
            confirm(self.window_, f"Abrir “{name}”?",
                    "O que está aberto agora será trocado. Salve antes se quiser guardar.", "Abrir", load, danger=False)
        else:
            load()

    def _ask_save(self, slot: int) -> None:
        if self.app.slot_used(slot):
            confirm(self.window_, f"Salvar em “{self.app.slot_label(slot)}”?",
                    "O que estava guardado neste perfil será substituído.", "Salvar",
                    lambda: self.app.save_slot(slot), danger=False)
        else:
            self.app.save_slot(slot)

    def _open_file(self) -> None:
        path, _kind = QFileDialog.getOpenFileName(self, "Abrir perfil", "", "Perfis (*.json)")
        if path:
            self._ask_replace(os.path.basename(path), lambda: self.app.load_file(path))

    def _save_file(self) -> None:
        path, _kind = QFileDialog.getSaveFileName(self, "Salvar perfil", "macro.json", "Perfis (*.json)")
        if path:
            self.app.save_file(path if path.lower().endswith(".json") else path + ".json")

    def _ask_uninstall(self) -> None:
        def second() -> None:
            confirm(self.window_, "Tem certeza?", "Macros, atalhos e ajustes serão apagados. Não dá para voltar atrás.",
                    "Desinstalar", go)

        def go() -> None:
            if self.app.uninstall():
                self.window_.quit()
            else:
                message(self.window_, "O app não está instalado",
                        "Ele está rodando direto da pasta. Para remover, feche o app e apague a pasta.")

        if paths.INSTALLED and self.app.uninstall():
            return      # o desinstalador confirma, pergunta sobre os perfis e fecha o app
        confirm(self.window_, "Desinstalar o AutoClick PRO?", "Remove o app, os atalhos do Windows e os seus perfis.",
                "Continuar", second)

    # ── exibição ───────────────────────────────────────────────
    def _show_mode(self) -> None:
        self.mode.set(theme.mode)

    def _show_update(self) -> None:
        release = self.app.release
        self.look.set_look(f"Atualizar para a {release.version}" if release else "Procurar atualização")
        self.look.setEnabled(self.app.update_progress is None)

    def _show_reader(self) -> None:
        ready, percent = self.app.reader_ready(), self.app.reader_progress
        self.reader_state.setText(
            "Instalada. Acha imagens e lê textos na tela, e só liga quando um macro usa." if ready else
            "Acha imagens e lê textos na tela. Baixe só se os seus macros forem usar.")
        self.reader_get.setVisible(not ready and screen_reader.package() is not None)
        self.reader_get.set_look("Baixar" if percent is None else f"Baixando {percent}%")

    def _show(self) -> None:
        self._show_reader()
        prefs = self.app.prefs
        self.updates.set(prefs.check_updates)
        self.sound.set(prefs.sound)
        self.roblox.set(prefs.multi_roblox)
        for name, cap in self.keys.items():
            cap.set_waiting(False)
            cap.setText(getattr(prefs, name).upper() or "Nenhuma")
            cap.updateGeometry()
        for field, name in zip(self.names, self.app.slot_names):
            if field.text().strip() != name:
                field.setText(name)
