"""Teclas do app em qualquer programa, sobre um gancho único da biblioteca `keyboard`.

`keyboard.add_hotkey` não serve aqui por dois motivos: ela dispara de novo a cada
repetição automática (segurar F6 ligaria e desligaria sem parar) e só dispara se
nenhuma outra tecla estiver apertada (F8 não pararia um macro que segura W).
"""
from __future__ import annotations

import time
from collections.abc import Callable, Iterable

import keyboard

# Pelo código da tecla, porque o Windows em português traduz os nomes ("seta acima")
_MODIFIERS = {29: "ctrl", 42: "shift", 54: "shift", 56: "alt", 91: "win", 92: "win"}
_ALT_GR = 541
_KEYS = {1: "esc", 14: "backspace", 15: "tab", 28: "enter", 57: "space", 58: "capslock",
         **{58 + n: f"f{n}" for n in range(1, 11)}, 87: "f11", 88: "f12"}
_ARROWS = {71: "home", 72: "up", 73: "pageup", 75: "left", 77: "right", 79: "end", 80: "down", 81: "pagedown",
           82: "insert", 83: "delete"}       # os mesmos códigos valem para o teclado numérico
_DIGITS = {n + 1: str(n % 10) for n in range(1, 11)}
_ALIASES = {"escape": "esc", "page up": "pageup", "page down": "pagedown", "caps lock": "capslock",
            "num lock": "numlock", "scroll lock": "scrolllock", "print screen": "printscreen", "windows": "win",
            "left windows": "win", "right windows": "win", "control": "ctrl", "del": "delete", "return": "enter"}
_KNOWN = {*_MODIFIERS.values(), *_KEYS.values(), *_ARROWS.values(), "pause", "numlock", "scrolllock", "printscreen"}
ORDER = ("ctrl", "alt", "shift", "win")

_REPEAT_S = 1.1      # o Windows espera no máximo 1 s antes de repetir uma tecla segurada
_HELD_S = 2.0        # sem notícia do modificador por esse tempo, supõe que a soltura se perdeu


def key_name(event) -> str:
    """Nome da tecla como o motor e os ajustes escrevem, em qualquer idioma do Windows."""
    scan, name = event.scan_code, (event.name or "").lower()
    if scan in _MODIFIERS:
        return _MODIFIERS[scan]
    if scan in _KEYS:
        return _KEYS[scan]
    if not getattr(event, "is_keypad", False):
        if scan in _ARROWS:
            return _ARROWS[scan]
        if scan in _DIGITS and len(name) == 1 and not name.isalpha():
            return _DIGITS[scan]          # com Shift, o nome seria "!" em vez de "1"
    return _ALIASES.get(name, name)


def parts(hotkey: str) -> tuple[frozenset[str], str]:
    names = [_ALIASES.get(part.strip().lower(), part.strip().lower()) for part in hotkey.split("+")]
    return frozenset(names[:-1]), names[-1]


class Hotkeys:
    """Liga teclas a ações. As ações rodam na thread do gancho."""

    def __init__(self) -> None:
        self._bound: list[tuple] = []
        self._hook = None
        self._held: dict[str, float] = {}      # modificador → último sinal
        self._down: dict[int, float] = {}      # tecla apertada → último sinal
        self._releases: dict[int, Callable[[], None]] = {}    # tecla apertada → o que fazer ao soltar

    def bind(self, actions: Iterable[tuple]) -> list[str]:
        """Troca todas as teclas. Cada item: (tecla, ação, vale com Ctrl, Alt ou Win apertado,
        ação ao soltar, opcional).

        Devolve as teclas que não puderam ser usadas.
        """
        self.unbind()
        refused = []
        for hotkey, action, always, *release in actions:
            modifiers, key = parts(hotkey)
            codes: set = set()
            if key not in _KNOWN and len(key) != 1 or key == "pause":
                try:
                    codes = set(keyboard.key_to_scan_codes(key))
                except (ValueError, TypeError):
                    if key != "pause":
                        refused.append(hotkey)
                        continue
            self._bound.append((modifiers, key, codes, always, action, release[0] if release else None))
        if self._bound:
            self._hook = keyboard.hook(self._on_event)
        return refused

    def unbind(self) -> None:
        hook, self._hook = self._hook, None
        self._bound = []
        self._held.clear()
        self._down.clear()
        releases, self._releases = self._releases, {}
        for release in releases.values():      # a soltura não seria mais ouvida
            release()
        if hook is not None:
            _unhook(hook)

    def _on_event(self, event) -> None:
        now, scan, name = time.monotonic(), event.scan_code, key_name(event)
        if event.event_type != "down":
            self._down.pop(scan, None)
            if scan in _MODIFIERS:
                self._held.pop(name, None)
            release = self._releases.pop(scan, None)
            if release:
                release()
            return
        repeated = now - self._down.get(scan, -10.0) < _REPEAT_S
        self._down[scan] = now
        if not repeated:
            self._fire(name, (event.name or "").lower(), scan, now)
        if scan in _MODIFIERS:
            self._held[name] = now

    def _fire(self, name: str, raw: str, scan: int, now: float) -> None:
        held = {m for m, seen in self._held.items() if now - seen < _HELD_S}
        best = None
        for modifiers, key, codes, always, action, release in self._bound:
            if key not in (name, raw) and (scan not in codes or name in _KNOWN):
                continue
            extra = held - modifiers - {"shift"}
            if modifiers <= self._held.keys() and (always or not extra):
                if best is None or len(modifiers) > len(best[0]):
                    best = (modifiers, action, release)
        if best:
            if best[2]:
                self._releases[scan] = best[2]
            best[1]()


class KeyListener:
    """Ouve uma tecla ou combinação e entrega o nome: "f6", "ctrl+c" ou só "ctrl"."""

    def __init__(self, heard: Callable[[str], None]) -> None:
        self._heard = heard
        self._held: set[str] = set()
        self._hook = keyboard.hook(self._on_event)

    def stop(self) -> None:
        hook, self._hook = self._hook, None
        if hook is not None:
            _unhook(hook)

    def _on_event(self, event) -> None:
        if event.scan_code == _ALT_GR or not event.name:
            return
        name, down = key_name(event), event.event_type == "down"
        if event.scan_code in _MODIFIERS:
            if down:
                self._held.add(name)
            elif name in self._held:       # soltou sem apertar outra: era só ele
                self._heard(name)
        elif down:
            self._heard("+".join([*(m for m in ORDER if m in self._held), name]))


def _unhook(hook) -> None:
    try:
        keyboard.unhook(hook)
    except (KeyError, ValueError):
        pass   # já foi solto por unhook_all
