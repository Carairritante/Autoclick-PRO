"""
core/recorder.py — Gravador de macro via pynput.

Captura eventos de mouse e teclado em tempo real, convertendo-os em
lista de MacroStep com timing automático (delay_ms = tempo entre ações).

O evento é gravado ao pressionar e refinado ao soltar, quando dá para saber se
foi um toque, uma tecla segurada, um clique, um arraste ou um duplo clique.
Só o deslocamento livre do mouse (sem botão) não é gravado.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass

from core.macro_schema import MacroStep

try:
    from pynput import mouse as _mouse, keyboard as _keyboard
    HAS_PYNPUT = True
except ImportError:
    HAS_PYNPUT = False

# Mapa pynput Key → nome do pyautogui/keyboard. Cobre TODAS as teclas
# que o pynput emite como Key.* — para nomes de chars normais, ver fallback abaixo.
_PYNPUT_KEY_MAP: dict[str, str] = {
    # Navegação / edição
    "Key.enter":        "enter",
    "Key.tab":          "tab",
    "Key.space":        "space",
    "Key.backspace":    "backspace",
    "Key.delete":       "delete",
    "Key.escape":       "escape",
    "Key.up":           "up",
    "Key.down":         "down",
    "Key.left":         "left",
    "Key.right":        "right",
    "Key.home":         "home",
    "Key.end":          "end",
    "Key.page_up":      "pageup",
    "Key.page_down":    "pagedown",
    "Key.insert":       "insert",
    # Função F1-F24
    "Key.f1":  "f1",  "Key.f2":  "f2",  "Key.f3":  "f3",  "Key.f4":  "f4",
    "Key.f5":  "f5",  "Key.f6":  "f6",  "Key.f7":  "f7",  "Key.f8":  "f8",
    "Key.f9":  "f9",  "Key.f10": "f10", "Key.f11": "f11", "Key.f12": "f12",
    "Key.f13": "f13", "Key.f14": "f14", "Key.f15": "f15", "Key.f16": "f16",
    "Key.f17": "f17", "Key.f18": "f18", "Key.f19": "f19", "Key.f20": "f20",
    # Modificadores (genérico + L/R explícito)
    "Key.shift":    "shift",
    "Key.shift_l":  "shiftleft",
    "Key.shift_r":  "shiftright",
    "Key.ctrl":     "ctrl",
    "Key.ctrl_l":   "ctrlleft",
    "Key.ctrl_r":   "ctrlright",
    "Key.alt":      "alt",
    "Key.alt_l":    "altleft",
    "Key.alt_r":    "altright",
    "Key.alt_gr":   "altright",   # AltGr em ABNT2 = alt direito
    "Key.cmd":      "win",
    "Key.cmd_l":    "winleft",
    "Key.cmd_r":    "winright",
    # Locks
    "Key.caps_lock":    "capslock",
    "Key.num_lock":     "numlock",
    "Key.scroll_lock":  "scrolllock",
    # Mídia / utilidades
    "Key.print_screen": "printscreen",
    "Key.pause":        "pause",
    "Key.menu":         "apps",        # tecla "context menu"
    "Key.media_play_pause":  "playpause",
    "Key.media_volume_mute": "volumemute",
    "Key.media_volume_down": "volumedown",
    "Key.media_volume_up":   "volumeup",
    "Key.media_previous":    "prevtrack",
    "Key.media_next":        "nexttrack",
}

# Botões do mouse pynput → string interna
_BTN_MAP: dict[str, str] = {
    "Button.left":   "left",
    "Button.right":  "right",
    "Button.middle": "middle",
}

_HOLD_MS         = 300   # a partir daqui, pressionar conta como segurar
_DRAG_PX         = 6     # deslocamento mínimo para contar como arraste
_DOUBLE_CLICK_MS = 400
_MODIFIERS = ("shift", "ctrl", "alt", "win")
_KEY_ALIASES = {"esc": "escape", "del": "delete", "return": "enter"}


def _normalize_key(name: str) -> str:
    """Iguala os nomes de tecla do pynput, do keyboard e do pyautogui."""
    name = name.lower().removeprefix("key.")
    if len(name) > 1:
        name = name.replace(" ", "").replace("_", "")
    return _KEY_ALIASES.get(name, name)


@dataclass
class _Held:
    """Tecla ou botão pressionado, à espera de ser solto."""
    step: MacroStep
    pressed_at: float


class MacroRecorder:
    """Grava eventos de mouse e teclado e converte para lista de MacroStep.

    Uso:
        rec = MacroRecorder()
        rec.start(capture_keyboard=True)
        # ... usuário age ...
        steps = rec.stop()   # retorna list[MacroStep] com timings reais
    """

    def __init__(self) -> None:
        self._steps: list[MacroStep] = []
        self._last_t: float = 0.0
        self._running = False
        self._ignore: set[str] = set()
        self._held_keys: dict[object, _Held] = {}
        self._held_buttons: dict[str, _Held] = {}
        self._last_click: tuple[MacroStep, float] | None = None
        self._mouse_listener = None
        self._key_listener = None
        self._lock = threading.Lock()   # mouse e teclado chegam em threads distintas

    # ─────────────────────────────────────────────────────────────
    # PUBLIC API
    # ─────────────────────────────────────────────────────────────
    def start(self, capture_keyboard: bool = True,
              ignore_keys: list[str] | None = None) -> bool:
        """Inicia gravação. Retorna False se pynput não está instalado.

        ignore_keys: atalhos do próprio app, que não devem entrar no macro.
        """
        if not HAS_PYNPUT:
            return False
        self._steps = []
        self._last_t = time.monotonic()
        self._ignore = {_normalize_key(k) for k in ignore_keys or [] if k}
        self._held_keys.clear()
        self._held_buttons.clear()
        self._last_click = None
        self._running = True

        self._mouse_listener = _mouse.Listener(
            on_click=self._on_mouse_click,
            on_scroll=self._on_mouse_scroll,
        )
        self._mouse_listener.start()

        if capture_keyboard:
            self._key_listener = _keyboard.Listener(
                on_press=self._on_key_press,
                on_release=self._on_key_release,
            )
            self._key_listener.start()

        return True

    def stop(self) -> list[MacroStep]:
        """Para a gravação e retorna os steps coletados."""
        self._running = False
        if self._mouse_listener:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
            self._mouse_listener = None
        if self._key_listener:
            try:
                self._key_listener.stop()
            except Exception:
                pass
            self._key_listener = None
        with self._lock:
            return list(self._steps)

    # ─────────────────────────────────────────────────────────────
    # INTERNAL LISTENERS
    # ─────────────────────────────────────────────────────────────
    def _elapsed(self, now: float) -> int:
        """Retorna ms desde o último evento e atualiza o timer."""
        ms = int((now - self._last_t) * 1000)
        self._last_t = now
        return ms

    def _index_of(self, step: MacroStep) -> int | None:
        """Posição do step por identidade (steps iguais são comuns)."""
        for i in range(len(self._steps) - 1, -1, -1):
            if self._steps[i] is step:
                return i
        return None

    # ── Mouse ────────────────────────────────────────────────────
    def _on_mouse_click(self, x, y, button, pressed) -> None:
        if not self._running:
            return
        btn = _BTN_MAP.get(str(button))
        if btn is None:
            return   # botões laterais: o app não os reproduz, e virariam cliques à esquerda
        now = time.monotonic()
        with self._lock:
            if pressed:
                step = MacroStep(action="click", x=x, y=y, button=btn,
                                 delay_ms=self._elapsed(now))
                self._steps.append(step)
                self._held_buttons[btn] = _Held(step, now)
            else:
                held = self._held_buttons.pop(btn, None)
                if held:
                    self._finish_click(held, x, y, now)

    def _finish_click(self, held: _Held, x: int, y: int, now: float) -> None:
        step = held.step
        idx = self._index_of(step)
        if idx is None:
            return
        held_ms = int((now - held.pressed_at) * 1000)
        moved = math.hypot(x - step.x, y - step.y) >= _DRAG_PX
        others_during = idx < len(self._steps) - 1

        if moved and not others_during:
            step.action = "drag"
            step.x2, step.y2 = x, y
            step.drag_duration_ms = max(50, held_ms)
            self._last_t = now
        elif moved or held_ms >= _HOLD_MS:
            step.action = "mouse_down"
            delay = self._elapsed(now)
            if moved:
                self._steps.append(MacroStep(action="move", x=x, y=y, delay_ms=delay))
                delay = 0
            self._steps.append(MacroStep(action="mouse_up", button=step.button,
                                         delay_ms=delay))
        elif not others_during:
            self._merge_double_click(step, idx, held.pressed_at)

    def _merge_double_click(self, step: MacroStep, idx: int, pressed_at: float) -> None:
        """Junta o clique ao anterior se os dois formam um duplo clique."""
        if self._last_click and idx > 0:
            prev, prev_t = self._last_click
            if (self._steps[idx - 1] is prev and prev.button == step.button
                    and (pressed_at - prev_t) * 1000 <= _DOUBLE_CLICK_MS
                    and math.hypot(step.x - prev.x, step.y - prev.y) < _DRAG_PX):
                prev.action = "double_click"
                self._steps.pop()
                # O tempo entre os dois cliques passa para o próximo step
                self._last_t = prev_t
                self._last_click = None
                return
        self._last_click = (step, pressed_at)

    def _on_mouse_scroll(self, x, y, dx, dy) -> None:
        if not self._running or dy == 0:
            return
        with self._lock:
            self._steps.append(MacroStep(
                action="scroll", x=x, y=y, scroll_dy=dy,
                delay_ms=self._elapsed(time.monotonic()),
            ))

    # ── Teclado ──────────────────────────────────────────────────
    @staticmethod
    def _key_id(key) -> object:
        """Identifica a tecla física: Shift muda o caractere, mas não o vk."""
        vk = getattr(key, "vk", None) or getattr(getattr(key, "value", None), "vk", None)
        return vk or str(key).lower()

    @staticmethod
    def _step_for_key(key) -> MacroStep | None:
        """Converte a tecla em step (sem delay). None se não reconhecida."""
        mapped = _PYNPUT_KEY_MAP.get(str(key))
        if mapped:
            return MacroStep(action="key_press", key=mapped)
        char = getattr(key, "char", None)
        if char:
            if len(char) == 1 and ord(char) < 0x20:
                # Ctrl+A=\x01, Ctrl+C=\x03...: o Ctrl vem no próprio caractere
                letter = chr(ord(char) + ord("a") - 1)
                if letter.isalpha():
                    return MacroStep(action="key_press", key=f"ctrl+{letter}")
                return None
            # ASCII imprimível → tecla real, que funciona em jogos e editores
            if len(char) == 1 and 0x20 < ord(char) < 0x7f:
                return MacroStep(action="key_press", key=char)
            # Non-ASCII (ç, ã, é, €, …) → precisa de KEYEVENTF_UNICODE via type
            return MacroStep(action="type", text=char)
        # Numpad com NumLock OFF: vk 96-105 = num0-num9
        vk = getattr(key, "vk", None)
        if vk is not None and 0x60 <= vk <= 0x69:
            return MacroStep(action="key_press", key=f"num{vk - 0x60}")
        return None

    def _on_key_press(self, key) -> None:
        if not self._running:
            return
        step = self._step_for_key(key)
        if step is None or _normalize_key(step.key or step.text or "") in self._ignore:
            return
        key_id = self._key_id(key)
        now = time.monotonic()
        with self._lock:
            if key_id in self._held_keys:
                return   # repetição automática do Windows ao segurar
            step.delay_ms = self._elapsed(now)
            self._steps.append(step)
            self._held_keys[key_id] = _Held(step, now)

    def _on_key_release(self, key) -> None:
        if not self._running:
            return
        now = time.monotonic()
        with self._lock:
            held = self._held_keys.pop(self._key_id(key), None)
            if held:
                self._finish_key(held, now)

    def _finish_key(self, held: _Held, now: float) -> None:
        step = held.step
        idx = self._index_of(step)
        if idx is None or not step.key or "+" in step.key and len(step.key) > 1:
            return   # texto e combos já são ações completas
        during = self._steps[idx + 1:]
        modifier = next((m for m in _MODIFIERS if step.key.startswith(m)), None)

        if modifier in ("shift", "ctrl") and during and self._absorb_modifier(
                modifier, step, idx, during):
            return
        if (now - held.pressed_at) * 1000 >= _HOLD_MS or (modifier and during):
            step.action = "key_down"
            step.key = step.key.lower()
            self._steps.append(MacroStep(action="key_up", key=step.key,
                                         delay_ms=self._elapsed(now)))

    def _absorb_modifier(self, modifier: str, step: MacroStep, idx: int,
                         during: list[MacroStep]) -> bool:
        """Tira o Ctrl/Shift da lista quando ele já está embutido nos steps.

        Ctrl+C chega como "ctrl+c", e Shift+a chega como "A".
        """
        still_held = [h.step for h in self._held_keys.values()]
        if any(s is h for s in during for h in still_held):
            return False
        if modifier == "ctrl":
            if not all(s.action == "key_press" and s.key.startswith("ctrl+")
                       for s in during):
                return False
        else:
            if not all(s.action == "type" or s.action == "key_press" and len(s.key) == 1
                       for s in during):
                return False
            for s in during:
                if s.action == "key_press":
                    s.action, s.text, s.key = "type", s.key, None
        during[0].delay_ms += step.delay_ms
        self._steps.pop(idx)
        return True
