"""
core/hotstrings.py — Expansão de atalhos de texto (estilo AutoHotkey hotstrings).

Usa lib `keyboard` (já presente). Mantém buffer dos últimos N chars digitados;
quando o buffer termina com um trigger registrado, simula Backspace × len(trigger)
e digita o expand via WindowsDriver.

Atomic write em save() — evita corromper o JSON se o app crashar no meio.
"""
from __future__ import annotations
import json
import os
import threading
import time
from typing import Callable

import keyboard


# Scan codes em vez de nomes: o Windows em português traduz nomes como "right shift"
_SHIFT_SCANS   = {42, 54}
_NEUTRAL_SCANS = _SHIFT_SCANS | {58, 541}   # Caps Lock e AltGr só mudam o caractere
_COMBO_SCANS   = {29, 56, 91, 92}           # Ctrl, Alt e Win: o que vier é atalho


class HotstringManager:
    BUFFER_SIZE = 64
    # Sem notícia da tecla por esse tempo, supõe que o aviso de soltura se perdeu
    # (acontece ao bloquear a tela com Win+L)
    _COMBO_TIMEOUT_S = 2.0

    def __init__(self, driver) -> None:
        self._driver = driver
        self._buffer: list[str] = []
        self._lock = threading.Lock()
        # Serializa expansions concorrentes: se usuário dispara 2 triggers em
        # sequência rapida, o save/restore do clipboard de uma não corrompe a
        # outra. Sem esse lock, OpenClipboard race entre threads.
        self._expand_lock = threading.Lock()
        self._hotstrings: list[dict] = []   # [{"trigger":":em:","expand":"...","enabled":True}]
        self._listening = False
        self._hook = None
        self._combo_held: dict[int, float] = {}   # Ctrl/Alt/Win apertados → instante
        # fast_mode: pula restauracao do clipboard apos paste (~3x mais rapido)
        # mas o usuario perde o que estava no clipboard antes da expansion.
        self.fast_mode = False
        # Callback opcional pra UI saber que disparou (estatística/visual)
        self.on_expand: Callable[[str], None] | None = None

    def load(self, path: str) -> None:
        if not os.path.exists(path):
            self._hotstrings = []
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (ValueError, OSError):
            data = []
        self._hotstrings = ([h for h in data if isinstance(h, dict)]
                            if isinstance(data, list) else [])

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._hotstrings, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    def get_all(self) -> list[dict]:
        with self._lock:
            return list(self._hotstrings)

    def set_all(self, hotstrings: list[dict]) -> None:
        with self._lock:
            self._hotstrings = list(hotstrings)
            self._buffer.clear()

    def start(self) -> None:
        if self._listening:
            return
        self._listening = True
        self._buffer.clear()
        self._combo_held.clear()
        self._hook = keyboard.hook(self._on_key)

    def stop(self) -> None:
        if not self._listening:
            return
        self._listening = False
        if self._hook is not None:
            try:
                keyboard.unhook(self._hook)
            except Exception:
                pass
            self._hook = None

    @property
    def is_running(self) -> bool:
        return self._listening

    def _on_key(self, event) -> None:
        # Roda na thread do hook do `keyboard` — evitar trabalho pesado
        scan = event.scan_code
        with self._lock:
            if scan in _COMBO_SCANS:
                if event.event_type == "down":
                    self._combo_held[scan] = time.monotonic()
                    self._buffer.clear()
                else:
                    self._combo_held.pop(scan, None)
                return
            if event.event_type != "down" or scan in _NEUTRAL_SCANS:
                return
            now = time.monotonic()
            if any(now - t < self._COMBO_TIMEOUT_S for t in self._combo_held.values()):
                return   # Ctrl+V, Alt+Tab...: não é texto digitado
            name = event.name or ""
            if name == "backspace":
                if self._buffer:
                    self._buffer.pop()
                return
            if name == "space":
                self._buffer.append(" ")
            elif name == "enter":
                self._buffer.clear()
                return
            elif len(name) == 1:
                self._buffer.append(name)
            else:
                # Tecla especial (setas, F1, Esc...) — limpa buffer
                self._buffer.clear()
                return
            if len(self._buffer) > self.BUFFER_SIZE:
                del self._buffer[: len(self._buffer) - self.BUFFER_SIZE]
            text = "".join(self._buffer)
            for hs in self._hotstrings:
                if not hs.get("enabled", True):
                    continue
                trig = hs.get("trigger", "")
                if trig and text.endswith(trig):
                    expand = hs.get("expand", "")
                    force = bool(hs.get("force_type", False))
                    self._buffer.clear()
                    # Schedule fora do hook pra não bloquear o keyboard
                    threading.Thread(
                        target=self._expand,
                        args=(len(trig), expand, force),
                        daemon=True,
                    ).start()
                    if self.on_expand:
                        try: self.on_expand(trig)
                        except Exception: pass
                    return

    def _expand(self, trigger_len: int, expand_text: str,
                 force_type: bool = False) -> None:
        # Serializa: se duas expansions disparam quase juntas, a segunda espera
        # a primeira terminar de salvar/restaurar o clipboard.
        with self._expand_lock:
            self._do_expand(trigger_len, expand_text, force_type)

    def _do_expand(self, trigger_len: int, expand_text: str,
                    force_type: bool = False) -> None:
        # 0. O último caractere do trigger costuma exigir Shift (":"). Ainda
        # apertado, ele transformaria o Ctrl+V em Ctrl+Shift+V.
        for key in ("shift", "shiftright"):
            self._driver.perform_key_up(key)
        # 1. Apaga o trigger (backspaces individuais — rápido o suficiente)
        for _ in range(trigger_len):
            self._driver.perform_type("key", "backspace")
        # Espera o app processar os backspaces antes de colar. Sem isso,
        # apps lentos (Discord, Roblox) ainda estao apagando quando o paste
        # chega — efeito visivel: a expansion come a 1a letra ou nada acontece.
        time.sleep(0.05)
        if not expand_text:
            return
        # 2a. Modo "forçar digitação": tecla-por-tecla via SendInput Unicode.
        # Necessário pra Roblox e jogos que bloqueiam Ctrl+V no chat.
        # Mais lento mas universal.
        if force_type:
            for ch in expand_text:
                self._driver.perform_type("char", ch)
            return
        # 2b. Modo padrão (paste): instantâneo, funciona na maioria dos apps.
        # Fallback char-by-char se clipboard falhar.
        if not self._driver.paste_text(expand_text, fast_mode=self.fast_mode):
            for ch in expand_text:
                self._driver.perform_type("char", ch)
