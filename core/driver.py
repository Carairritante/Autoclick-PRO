"""
core/driver.py — Camada de acesso ao Windows.

TODOS os usos de ctypes.windll estão isolados neste arquivo.
Para portar para outro OS, substitua apenas as implementações desta classe.
"""
from __future__ import annotations

import base64
import ctypes
import functools
import glob
import io
import os
import re
import time
from ctypes import wintypes
from typing import Callable, Tuple

import pyautogui

from core.paths import APP_DIR
from core.windows import list_visible_windows


def _autodetect_tesseract() -> None:
    """Procura tesseract.exe em locais comuns e configura pytesseract.

    O instalador já traz um, na pasta do app. Se o PC tiver outro com mais
    idiomas, usa o do PC.
    """
    candidates = [
        os.path.join(APP_DIR, "tesseract", "tesseract.exe"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidates.append(os.path.join(local_app, "AutoClickPro", "tesseract", "tesseract.exe"))

    def languages(path: str) -> int:
        return len(glob.glob(os.path.join(os.path.dirname(path), "tessdata", "*.traineddata")))

    found = [path for path in candidates if os.path.exists(path)]
    if found:
        try:
            import pytesseract
            pytesseract.pytesseract.tesseract_cmd = max(found, key=languages)   # no empate, o do app
        except ImportError:
            pass


_autodetect_tesseract()

# ── Flags de mouse para user32.SendInput (INPUT_MOUSE) ────────────────────────
_INPUT_MOUSE           = 0        # windll: tipo de input mouse
_MOUSEEVENTF_MOVE      = 0x0001   # windll: mover cursor
_MOUSEEVENTF_LEFTDOWN  = 0x0002   # windll: botão esquerdo press
_MOUSEEVENTF_LEFTUP    = 0x0004   # windll: botão esquerdo release
_MOUSEEVENTF_RIGHTDOWN = 0x0008   # windll: botão direito press
_MOUSEEVENTF_RIGHTUP   = 0x0010   # windll: botão direito release
_MOUSEEVENTF_MIDDLEDOWN= 0x0020   # windll: botão do meio press
_MOUSEEVENTF_MIDDLEUP  = 0x0040   # windll: botão do meio release
_MOUSEEVENTF_WHEEL     = 0x0800   # windll: scroll vertical
_MOUSEEVENTF_ABSOLUTE  = 0x8000   # windll: coords em espaço 0-65535
_MOUSEEVENTF_VIRTUALDESK = 0x4000 # windll: 0-65535 cobre TODOS os monitores
# Movimento absoluto considerando todos os monitores (ver _normalize_coords)
_MOUSEEVENTF_MOVE_ABS  = (_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE
                          | _MOUSEEVENTF_VIRTUALDESK)
_WHEEL_DELTA           = 120      # unidade padrão de scroll do Windows

# Mapeia botão → (flag_down, flag_up) para SendInput
_BTN_SINPUT: dict[str, tuple[int, int]] = {
    "left":   (_MOUSEEVENTF_LEFTDOWN,   _MOUSEEVENTF_LEFTUP),
    "right":  (_MOUSEEVENTF_RIGHTDOWN,  _MOUSEEVENTF_RIGHTUP),
    "middle": (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP),
}

# ── Estruturas ctypes para user32.SendInput ────────────────────────────────────

class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx",          ctypes.c_long),
        ("dy",          ctypes.c_long),
        ("mouseData",   wintypes.DWORD),
        ("dwFlags",     wintypes.DWORD),
        ("time",        wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk",         wintypes.WORD),
        ("wScan",       wintypes.WORD),
        ("dwFlags",     wintypes.DWORD),
        ("time",        wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi",      _MOUSEINPUT),
        ("ki",      _KEYBDINPUT),
        ("padding", ctypes.c_byte * 28),
    ]

class _INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_u",   _INPUT_UNION),
    ]

_INPUT_KEYBOARD       = 1       # windll: tipo de input (teclado)
_KEYEVENTF_UNICODE    = 0x0004  # windll: flag — enviar caractere pelo valor Unicode
_KEYEVENTF_KEYUP      = 0x0002  # windll: flag — evento de soltura de tecla
_KEYEVENTF_SCANCODE   = 0x0008  # windll: flag — enviar scan code de hardware
_KEYEVENTF_EXTENDEDKEY= 0x0001  # windll: flag — tecla estendida (setas, ins, del…)

# VKs que precisam de KEYEVENTF_EXTENDEDKEY para gerar o scan code correto
_EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24,        # PgUp, PgDn, End, Home
    0x25, 0x26, 0x27, 0x28,        # Left, Up, Right, Down
    0x2D, 0x2E,                    # Insert, Delete
    0x5B, 0x5C,                    # Win esq/dir
    0x6F,                          # Numpad /
}

# Mapa de nome de tecla → Virtual Key code (usado para gerar scan code via MapVirtualKeyW)
_VK_MAP: dict[str, int] = {
    'enter': 0x0D, 'return': 0x0D,
    'tab': 0x09,
    'space': 0x20,
    'backspace': 0x08,
    'delete': 0x2E, 'del': 0x2E,
    'escape': 0x1B, 'esc': 0x1B,
    'shift': 0x10,
    'ctrl': 0x11, 'control': 0x11,
    'alt': 0x12,
    'win': 0x5B,
    'up': 0x26, 'down': 0x28, 'left': 0x25, 'right': 0x27,
    'home': 0x24, 'end': 0x23,
    'pageup': 0x21, 'pgup': 0x21,
    'pagedown': 0x22, 'pgdn': 0x22,
    'insert': 0x2D,
    'f1': 0x70, 'f2': 0x71, 'f3': 0x72,  'f4': 0x73,
    'f5': 0x74, 'f6': 0x75, 'f7': 0x76,  'f8': 0x77,
    'f9': 0x78, 'f10': 0x79, 'f11': 0x7A, 'f12': 0x7B,
    'capslock': 0x14, 'numlock': 0x90, 'scrolllock': 0x91,
    'printscreen': 0x2C, 'pause': 0x13,
}
for _c in 'abcdefghijklmnopqrstuvwxyz':
    _VK_MAP[_c] = ord(_c.upper())
for _d in '0123456789':
    _VK_MAP[_d] = ord(_d)

# Modificadores esquerdos têm o mesmo scan code do genérico
_LEFT_MODIFIERS = {"shiftleft": "shift", "ctrlleft": "ctrl",
                   "altleft": "alt", "winleft": "win"}

# Nomes que a biblioteca keyboard usa ao detectar uma tecla, e outras grafias comuns
_KEY_ALIASES = {
    "page up": "pageup", "page down": "pagedown", "print screen": "printscreen",
    "caps lock": "capslock", "num lock": "numlock", "scroll lock": "scrolllock",
    "windows": "win", "left windows": "winleft", "right windows": "winright", "menu": "apps",
    "left shift": "shiftleft", "right shift": "shiftright", "left ctrl": "ctrlleft",
    "right ctrl": "ctrlright", "left alt": "altleft", "right alt": "altright",
    "alt gr": "altright", "altgr": "altright", "play/pause media": "playpause",
    "volume mute": "volumemute", "volume up": "volumeup", "volume down": "volumedown",
    "next track": "nexttrack", "previous track": "prevtrack", "plus": "+",
}

# ⚠ CRÍTICO em x64: sem argtypes, ctypes trunca o ponteiro LPINPUT a 32 bits
# causando falha silenciosa intermitente do SendInput (cliques que não disparam).
_user32 = ctypes.windll.user32
_user32.SendInput.argtypes  = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
_user32.SendInput.restype   = wintypes.UINT
_user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_user32.SetCursorPos.restype  = ctypes.c_int
_user32.mouse_event.argtypes  = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.DWORD, ctypes.c_void_p]
_user32.mouse_event.restype   = None

# Clipboard: argtypes definidos uma vez aqui em vez de a cada chamada de
# set_clipboard_text (evita race condition e overhead repetido).
_kernel32 = ctypes.windll.kernel32
_kernel32.GlobalAlloc.argtypes  = [ctypes.c_uint, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype   = ctypes.c_void_p
_kernel32.GlobalLock.argtypes   = [ctypes.c_void_p]
_kernel32.GlobalLock.restype    = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
_kernel32.GlobalUnlock.restype  = ctypes.c_int
_kernel32.GlobalSize.argtypes   = [ctypes.c_void_p]
_kernel32.GlobalSize.restype    = ctypes.c_size_t
_kernel32.GlobalFree.argtypes   = [ctypes.c_void_p]
_kernel32.GlobalFree.restype    = ctypes.c_void_p
_user32.OpenClipboard.argtypes  = [ctypes.c_void_p]
_user32.OpenClipboard.restype   = ctypes.c_int
_user32.EmptyClipboard.restype  = ctypes.c_int
_user32.CloseClipboard.restype  = ctypes.c_int
_user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
_user32.SetClipboardData.restype  = ctypes.c_void_p
_user32.GetClipboardData.argtypes = [ctypes.c_uint]
_user32.GetClipboardData.restype  = ctypes.c_void_p

# ── Estrutura de ponto (usada por WindowFromPoint / ScreenToClient) ────────────
class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

# ── Constantes de mensagens de janela e modificadores de botão ────────────────
_WM_LBUTTONDOWN, _WM_LBUTTONUP = 0x0201, 0x0202
_WM_RBUTTONDOWN, _WM_RBUTTONUP = 0x0204, 0x0205
_WM_MBUTTONDOWN, _WM_MBUTTONUP = 0x0207, 0x0208
_WM_MOUSEMOVE                  = 0x0200
_MK_LBUTTON, _MK_RBUTTON, _MK_MBUTTON = 0x0001, 0x0002, 0x0010

# Mapeia botão → (press, release, modificador) para PostMessage.
# WM_xBUTTONDBLCLK é sempre WM_xBUTTONDOWN + 2.
_BTN_POST: dict[str, tuple[int, int, int]] = {
    "left":   (_WM_LBUTTONDOWN, _WM_LBUTTONUP, _MK_LBUTTON),
    "right":  (_WM_RBUTTONDOWN, _WM_RBUTTONUP, _MK_RBUTTON),
    "middle": (_WM_MBUTTONDOWN, _WM_MBUTTONUP, _MK_MBUTTON),
}
_CF_DIB, _CF_UNICODETEXT, _CF_HDROP = 8, 13, 15   # imagem, texto e arquivos copiados
_CLR_INVALID = 0xFFFFFFFF   # GetPixel fora da área visível

# Controles que o Windows não entrega como caractere: precisam ser a tecla
_CHAR_KEYS = {"\n": "enter", "\t": "tab"}


def _always() -> bool:
    return True


@functools.lru_cache(maxsize=64)
def _load_template(image_data_b64: str):
    """Imagem a procurar, em tons de cinza. None se estiver danificada."""
    import cv2
    import numpy as np
    from PIL import Image
    try:
        image = Image.open(io.BytesIO(base64.b64decode(image_data_b64)))
        return cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    except Exception:
        return None


def _locate(template, screen, threshold: float) -> tuple[int, int] | None:
    """(x, y) de onde `template` mais se parece com `screen` (ambos em cinza), ou None.

    Entre pontos praticamente iguais, como vários botões idênticos, vale o de cima.
    """
    import cv2
    import numpy as np
    if template.shape[0] > screen.shape[0] or template.shape[1] > screen.shape[1]:
        return None
    if template.std() < 1:
        # Uma cor só: a correlação daria 100% em qualquer lugar da tela.
        # Compara o tom, aceitando 6 níveis de diferença com 90% de semelhança.
        diff = cv2.matchTemplate(screen, template, cv2.TM_SQDIFF) / template.size
        score = 1 - np.sqrt(np.maximum(diff, 0)) / 64
    else:
        score = cv2.matchTemplate(screen, template, cv2.TM_CCOEFF_NORMED)
    best = float(score.max())
    # Uma cópia idêntica pode dar 0,9999 por arredondamento
    if best < min(threshold, 0.999):
        return None
    y, x = np.unravel_index(np.argmax(score >= best - 0.005), score.shape)
    return int(x), int(y)


class WindowsDriver:
    """Encapsula todas as interações com o WinAPI (windll) e pyautogui.

    Concentra windll.user32, windll.dwmapi — facilita portabilidade futura.
    """

    def _send_mouse(self, flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> None:
        """Envia um único evento de mouse via user32.SendInput (INPUT_MOUSE).

        windll: user32.SendInput — API unificada de input, substitui mouse_event
        """
        inp = (_INPUT * 1)()
        inp[0].type          = _INPUT_MOUSE
        inp[0].mi.dx         = dx
        inp[0].mi.dy         = dy
        inp[0].mi.mouseData  = data
        inp[0].mi.dwFlags    = flags
        ctypes.windll.user32.SendInput(1, inp, ctypes.sizeof(_INPUT))

    def _normalize_coords(self, x: int, y: int) -> tuple[int, int]:
        """Converte coordenadas de tela para espaço normalizado 0-65535.

        windll: user32.GetSystemMetrics — área virtual (todos os monitores)
        Necessário para MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK. A origem
        pode ser negativa quando há monitor à esquerda ou acima do principal.
        Mira o centro do pixel para o arredondamento do Windows não desviar 1px.
        """
        metric = ctypes.windll.user32.GetSystemMetrics
        left, top = metric(76), metric(77)      # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
        width  = max(1, metric(78))             # SM_CXVIRTUALSCREEN
        height = max(1, metric(79))             # SM_CYVIRTUALSCREEN

        def norm(value: int, origin: int, size: int) -> int:
            offset = min(max(int(value) - origin, 0), size - 1)
            return (2 * offset + 1) * 65536 // (2 * size)

        return norm(x, left, width), norm(y, top, height)

    def perform_click(
        self,
        x: int | None = None,
        y: int | None = None,
        button: str = "left",
        double: bool = False,
        burst: int = 1,
    ) -> None:
        """Move o cursor (se x/y fornecidos) e dispara clique via SendInput.

        windll: user32.SendInput com INPUT_MOUSE — substitui mouse_event legado.
        Usa MOUSEEVENTF_ABSOLUTE para posicionamento exato independente de DPI.
        """
        if x is not None and y is not None:
            nx, ny = self._normalize_coords(x, y)
            self._send_mouse(_MOUSEEVENTF_MOVE_ABS, dx=nx, dy=ny)
        down, up = _BTN_SINPUT.get(button, _BTN_SINPUT["left"])
        n = burst * (2 if double else 1)
        for _ in range(n):
            self._send_mouse(down)
            self._send_mouse(up)

    def perform_mouse_down(
        self,
        x: int | None = None,
        y: int | None = None,
        button: str = "left",
    ) -> None:
        """Move o cursor (se x/y) e PRESSIONA o botão sem soltar.

        Combine com perform_mouse_up pra simular hold/release de minigames
        (pesca de jogos com barra, charge attacks, drag manual, etc).
        """
        if x is not None and y is not None:
            nx, ny = self._normalize_coords(x, y)
            self._send_mouse(_MOUSEEVENTF_MOVE_ABS, dx=nx, dy=ny)
        down, _ = _BTN_SINPUT.get(button, _BTN_SINPUT["left"])
        self._send_mouse(down)

    def perform_mouse_up(self, button: str = "left") -> None:
        """Solta o botão previamente pressionado por perform_mouse_down."""
        _, up = _BTN_SINPUT.get(button, _BTN_SINPUT["left"])
        self._send_mouse(up)

    def perform_scroll(
        self,
        x: int | None = None,
        y: int | None = None,
        dy: int = 3,
        smooth: bool = False,
        smooth_substeps_per_unit: int = 6,
        smooth_step_ms: int = 30,
        keep_going: Callable[[], bool] = _always,
    ) -> None:
        """Rola o scroll vertical na posição dada via SendInput.

        windll: user32.SendInput com MOUSEEVENTF_WHEEL — substitui mouse_event legado.
        dy positivo = scroll para cima, negativo = scroll para baixo.

        smooth=False: 1 evento de wheel de dy unidades — comportamento clássico
                      (parece "puxão" em apps que não interpolam scroll).
        smooth=True:  quebra cada unidade em N micro-scrolls com sleep entre eles
                      — visualmente fluido em navegadores, PDFs, leitores. Custa
                      |dy| * substeps eventos + (substeps-1) * sleeps.
        keep_going: consultado a cada micro-scroll; False encerra a rolagem.
        """
        if x is not None and y is not None:
            nx, ny = self._normalize_coords(x, y)
            self._send_mouse(_MOUSEEVENTF_MOVE_ABS, dx=nx, dy=ny)
        if not smooth or dy == 0:
            self._send_mouse(_MOUSEEVENTF_WHEEL, data=int(dy * _WHEEL_DELTA))
            return
        sub_per_unit = max(1, smooth_substeps_per_unit)
        total = abs(dy) * sub_per_unit
        sub_delta = (_WHEEL_DELTA // sub_per_unit) * (1 if dy > 0 else -1)
        step_s = max(0, smooth_step_ms) / 1000
        for i in range(total):
            if not keep_going():
                return
            self._send_mouse(_MOUSEEVENTF_WHEEL, data=sub_delta)
            if step_s > 0 and i < total - 1:
                time.sleep(step_s)

    def perform_drag(
        self,
        x1: int, y1: int,
        x2: int, y2: int,
        duration_ms: int = 300,
        button: str = "left",
        keep_going: Callable[[], bool] = _always,
    ) -> None:
        """Click-hold-drag de (x1,y1) até (x2,y2). Usa SendInput — funciona no Roblox.

        Interpola movimento em N passos durante duration_ms para parecer movimento real.
        Sem PostMessage — Raw Input aceita SendInput nativamente.
        keep_going: consultado a cada movimento; False solta o botão onde estiver.
        """
        # 1. Move até origem
        nx, ny = self._normalize_coords(x1, y1)
        self._send_mouse(_MOUSEEVENTF_MOVE_ABS, dx=nx, dy=ny)
        # 2. Pressiona botão
        down, up = _BTN_SINPUT.get(button, _BTN_SINPUT["left"])
        self._send_mouse(down)
        # 3. Interpola moves até destino — try/finally garante que o botão SEMPRE
        # solta mesmo se for interrompido por exceção; senão o mouse fica "preso"
        try:
            steps = max(10, duration_ms // 10)
            step_ms = duration_ms / steps / 1000
            for i in range(1, steps + 1):
                if not keep_going():
                    break
                t = i / steps
                cx = int(x1 + (x2 - x1) * t)
                cy = int(y1 + (y2 - y1) * t)
                nx, ny = self._normalize_coords(cx, cy)
                self._send_mouse(_MOUSEEVENTF_MOVE_ABS, dx=nx, dy=ny)
                time.sleep(step_ms)
        finally:
            # 4. Solta botão (sempre — mesmo em interrupção)
            self._send_mouse(up)

    def perform_type(self, kind: str, value: str) -> None:
        """Digita um caractere ou pressiona uma tecla especial.

        Quebra de linha e tab viram Enter e Tab: navegadores e apps como o
        Discord descartam esses caracteres quando chegam como Unicode.
        Para chars: usa SendInput com KEYEVENTF_UNICODE — funciona com qualquer
        layout de teclado (ABNT2, QWERTY, AZERTY) e qualquer caractere Unicode
        (ã, ç, à, ê, €, etc).
        Para teclas especiais (enter, tab, f1…): usa SendInput com scan code de
        hardware — aceito pelo Roblox e outros jogos que usam Raw Input.
        Para combos (ctrl+c, alt+f4, shift+tab): idem, via _send_combo_scancode.
        """
        if kind == "char" and value == "\r":
            return   # texto copiado do Windows usa \r\n: o \n já vira Enter
        if kind == "char" and value not in _CHAR_KEYS:
            self._send_unicode(value)
            return
        value = _CHAR_KEYS.get(value, value)
        # Combo (ex: "ctrl+c") → SendInput scan codes
        if "+" in value and value != "+":
            parts = [p.strip().lower() for p in value.split("+") if p.strip()]
            if value.endswith("+"):
                parts.append("+")   # ctrl++: o último + é a própria tecla
            if len(parts) >= 2:
                self._send_combo_scancode(parts)
                return
        name, vk = self._key(value)
        if vk and self._send_scancode(vk):
            return
        if len(name) == 1 and not name.isascii():
            self._send_unicode(name)   # tecla que não existe neste teclado
        else:
            pyautogui.press(name)      # numpad, mídia, F13 em diante e símbolos com Shift

    @staticmethod
    def _key(value: str) -> tuple[str, int]:
        """(nome, código virtual) da tecla. Código 0: só o pyautogui a conhece."""
        name = value if len(value) == 1 else " ".join(value.lower().split())
        name = _KEY_ALIASES.get(name, name)
        vk = _VK_MAP.get(_LEFT_MODIFIERS.get(name, name.lower()), 0)
        if not vk and len(name) == 1 and ord(name) < 0x10000:
            # ç, ;, / e outros mudam de lugar conforme o teclado: pergunta ao Windows.
            # O byte alto diz se precisaria de Shift, Ctrl ou Alt; 0xFFFF é "não existe".
            code = int(ctypes.windll.user32.VkKeyScanW(ord(name))) & 0xFFFF
            vk = code if code < 0x100 else 0
        return name, vk

    def perform_key_down(self, key: str) -> None:
        """Pressiona uma tecla sem soltar. Combine com perform_key_up."""
        self._hold_key(key, down=True)

    def perform_key_up(self, key: str) -> None:
        """Solta uma tecla pressionada por perform_key_down."""
        self._hold_key(key, down=False)

    def _hold_key(self, key: str, down: bool) -> None:
        name, vk = self._key(key)
        scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0) if vk else 0
        if not scan:
            (pyautogui.keyDown if down else pyautogui.keyUp)(name)
            return
        flags = _KEYEVENTF_SCANCODE
        if vk in _EXTENDED_VKS:
            flags |= _KEYEVENTF_EXTENDEDKEY
        if not down:
            flags |= _KEYEVENTF_KEYUP
        inp = (_INPUT * 1)()
        inp[0].type       = _INPUT_KEYBOARD
        inp[0].ki.wScan   = scan
        inp[0].ki.dwFlags = flags
        ctypes.windll.user32.SendInput(1, inp, ctypes.sizeof(_INPUT))

    def _send_scancode(self, vk: int) -> bool:
        """Envia key press/release via SendInput com KEYEVENTF_SCANCODE.

        Simula hardware real — aceito por jogos com Raw Input (Roblox, etc).
        MapVirtualKeyW converte o VK para o scan code correto do layout atual.
        Retorna False se a tecla não tem scan code no layout (chamador faz fallback).
        """
        scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
        if scan == 0:
            return False  # tecla não mapeada — chamador usa pyautogui como fallback
        ext  = _KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
        inputs = (_INPUT * 2)()
        inputs[0].type       = _INPUT_KEYBOARD
        inputs[0].ki.wVk     = 0
        inputs[0].ki.wScan   = scan
        inputs[0].ki.dwFlags = _KEYEVENTF_SCANCODE | ext
        inputs[1].type       = _INPUT_KEYBOARD
        inputs[1].ki.wVk     = 0
        inputs[1].ki.wScan   = scan
        inputs[1].ki.dwFlags = _KEYEVENTF_SCANCODE | _KEYEVENTF_KEYUP | ext
        ctypes.windll.user32.SendInput(2, inputs, ctypes.sizeof(_INPUT))
        return True

    def _send_combo_scancode(self, keys: list[str]) -> None:
        """Envia combo (ex: ctrl+c) via SendInput scan codes — aceito pelo Roblox.

        Envia key-down de todas as teclas em ordem, depois key-up em ordem reversa,
        num único SendInput para garantir que o OS não intercale outros eventos.
        Se qualquer tecla não mapeia para scan code, cai pra pyautogui.hotkey.
        """
        keys, vks = map(list, zip(*map(self._key, keys)))
        if not all(vks):
            pyautogui.hotkey(*keys)
            return
        # Resolve scan codes uma vez; se alguma der 0, fallback pra pyautogui
        scans = [ctypes.windll.user32.MapVirtualKeyW(vk, 0) for vk in vks]
        if any(s == 0 for s in scans):
            pyautogui.hotkey(*keys)
            return
        n = len(vks)
        inputs = (_INPUT * (n * 2))()
        for i, vk in enumerate(vks):
            ext  = _KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
            inputs[i].type       = _INPUT_KEYBOARD
            inputs[i].ki.wVk     = 0
            inputs[i].ki.wScan   = scans[i]
            inputs[i].ki.dwFlags = _KEYEVENTF_SCANCODE | ext
        for i, vk in enumerate(reversed(vks)):
            ext  = _KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
            inputs[n + i].type       = _INPUT_KEYBOARD
            inputs[n + i].ki.wVk     = 0
            inputs[n + i].ki.wScan   = scans[n - 1 - i]
            inputs[n + i].ki.dwFlags = _KEYEVENTF_SCANCODE | _KEYEVENTF_KEYUP | ext
        ctypes.windll.user32.SendInput(n * 2, inputs, ctypes.sizeof(_INPUT))

    def _send_unicode(self, char: str) -> None:
        """Envia um caractere Unicode via user32.SendInput.

        windll: user32.SendInput com flags KEYEVENTF_UNICODE + KEYEVENTF_KEYUP
        Independente do layout de teclado — envia o codepoint diretamente.
        """
        # Emoji e outros acima de U+FFFF ocupam duas unidades UTF-16
        raw = char.encode("utf-16-le")
        units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
        n = len(units)
        inputs = (_INPUT * (n * 2))()
        for i, unit in enumerate(units):
            for item, flags in ((inputs[i], _KEYEVENTF_UNICODE),
                                (inputs[n + i], _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP)):
                item.type       = _INPUT_KEYBOARD
                item.ki.wScan   = unit
                item.ki.dwFlags = flags
        # windll: user32.SendInput — envia evento de teclado Unicode
        ctypes.windll.user32.SendInput(n * 2, inputs, ctypes.sizeof(_INPUT))

    def perform_click_virtual(
        self,
        x: int,
        y: int,
        button: str = "left",
        double: bool = False,
        burst: int = 1,
    ) -> None:
        """Envia clique via PostMessage sem mover o cursor físico do mouse.

        windll: user32.WindowFromPoint  — HWND da janela na coordenada dada
        windll: user32.ScreenToClient   — converte coord de tela para cliente
        windll: user32.PostMessageW     — envia WM_LBUTTONDOWN/UP à fila da janela

        Funciona para browsers, apps desktop, etc.
        Não funciona em jogos DirectX/OpenGL que ignoram a message queue.
        """
        user32 = ctypes.windll.user32

        user32.WindowFromPoint.argtypes = [_POINT]
        user32.WindowFromPoint.restype  = wintypes.HWND

        pt = _POINT(int(x), int(y))
        hwnd = user32.WindowFromPoint(pt)
        if not hwnd:
            return

        user32.ScreenToClient(hwnd, ctypes.byref(pt))
        self._post_click(hwnd, pt, button, double, burst)

    def _post_click(self, hwnd: int, pt: _POINT, button: str, double: bool,
                    burst: int, hover: bool = False) -> None:
        """Posta os cliques na fila da janela. pt em coordenadas de cliente.

        O segundo clique de um duplo é WM_xBUTTONDBLCLK: o Windows só junta dois
        cliques em um duplo quando vêm do mouse, nunca em mensagens postadas.
        """
        post = ctypes.windll.user32.PostMessageW
        lp = (pt.y << 16) | (pt.x & 0xFFFF)
        down, up, mk = _BTN_POST.get(button, _BTN_POST["left"])
        for _ in range(burst):
            for press in ((down, down + 2) if double else (down,)):
                if hover:
                    post(hwnd, _WM_MOUSEMOVE, 0, lp)
                post(hwnd, press, mk, lp)
                post(hwnd, up,    0,  lp)

    def get_hwnd_at(self, x: int, y: int) -> tuple[int, str]:
        """Retorna (hwnd, título) da janela na coordenada de tela dada.

        windll: user32.WindowFromPoint  — HWND da janela na posição
        windll: user32.GetWindowTextW   — título da janela
        """
        user32 = ctypes.windll.user32
        user32.WindowFromPoint.argtypes = [_POINT]
        user32.WindowFromPoint.restype  = wintypes.HWND

        hwnd = user32.WindowFromPoint(_POINT(int(x), int(y)))
        if not hwnd:
            return 0, ""

        # Subir até a janela-raiz (ignora sub-controles dentro da janela)
        root = user32.GetAncestor(hwnd, 2)  # GA_ROOT = 2
        if root:
            hwnd = root

        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        return hwnd, buf.value

    def _find_deepest_child_hwnd(self, root_hwnd: int, x_screen: int, y_screen: int) -> int:
        """Desce a hierarquia de HWNDs filhos pra achar o que realmente recebe input.

        Útil pra Discord/Electron/Chrome onde o HWND principal é só o frame e
        o controle que processa o clique é um filho profundo.

        windll: user32.RealChildWindowFromPoint (espera ponto em coords de CLIENTE do pai)
                user32.ScreenToClient (converte screen → client)
        """
        u32 = ctypes.windll.user32
        u32.RealChildWindowFromPoint.argtypes = [wintypes.HWND, _POINT]
        u32.RealChildWindowFromPoint.restype  = wintypes.HWND

        current = root_hwnd
        for _ in range(32):  # cap recursão por segurança
            pt = _POINT(int(x_screen), int(y_screen))
            u32.ScreenToClient(current, ctypes.byref(pt))
            child = u32.RealChildWindowFromPoint(current, pt)
            if not child or child == current:
                break
            current = child
        return current

    def perform_click_to_hwnd(
        self,
        hwnd: int,
        x_screen: int,
        y_screen: int,
        button: str = "left",
        double: bool = False,
        burst: int = 1,
    ) -> None:
        """Envia clique a um HWND específico via PostMessage sem mover o cursor.

        Estratégia melhorada:
          1. Desce até o HWND filho real que recebe input (Discord/Electron usam aninhamento)
          2. Posta WM_MOUSEMOVE primeiro (alguns apps exigem "hover" antes de clique)
          3. Posta WM_LBUTTONDOWN/UP no HWND correto com coords no cliente DELE

        Funciona em apps Win32 padrão e Electron. Não funciona em jogos DirectX
        que ignoram a message queue (Roblox, etc) — use modo "foco temporário".

        windll: user32.RealChildWindowFromPoint, ScreenToClient, PostMessageW
        """
        u32 = ctypes.windll.user32
        # Achar o filho real que recebe input na posição da tela
        target = self._find_deepest_child_hwnd(hwnd, x_screen, y_screen) or hwnd

        # Converter screen → client coords desse target específico
        pt = _POINT(int(x_screen), int(y_screen))
        u32.ScreenToClient(target, ctypes.byref(pt))
        self._post_click(target, pt, button, double, burst, hover=True)

    def perform_move(self, x: int, y: int) -> None:
        """Move o cursor para a posição dada sem clicar.

        windll: user32.SetCursorPos — move cursor para coordenadas absolutas
        """
        ctypes.windll.user32.SetCursorPos(int(x), int(y))  # windll: user32.SetCursorPos

    def get_position(self) -> Tuple[int, int]:
        """Retorna (x, y) da posição atual do cursor via pyautogui."""
        return pyautogui.position()

    def window_exists(self, hwnd: int) -> bool:
        """windll: user32.IsWindow — False se a janela foi fechada."""
        return bool(ctypes.windll.user32.IsWindow(hwnd))

    def find_window(self, hwnd: int, title: str) -> int:
        """A própria janela, ou a de mesmo título se o programa foi reaberto. 0 se nenhuma."""
        if self.window_exists(hwnd):
            return hwnd
        return next((other for other, name in list_visible_windows() if title and name == title), 0)

    def get_window_rect(self, hwnd: int) -> tuple[int, int, int, int] | None:
        """Retorna (left, top, width, height) da janela ou None se hwnd inválido.

        Também None se estiver minimizada: o Windows a informa em (-32000, -32000).

        windll: user32.GetWindowRect — rect em coordenadas de tela
        """
        rect = wintypes.RECT()
        if ctypes.windll.user32.IsIconic(hwnd):
            return None
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return (rect.left, rect.top,
                    rect.right - rect.left, rect.bottom - rect.top)
        return None

    def get_pixel_color(self, x: int, y: int) -> tuple[int, int, int]:
        """Retorna (R, G, B) do pixel na coordenada de tela dada via GDI.

        Lança OSError se o ponto estiver fora da tela (monitor desligado, por
        exemplo). Sem isso o erro seria lido como branco (255, 255, 255).

        windll: user32.GetDC + gdi32.GetPixel + user32.ReleaseDC
        """
        # try/finally garante ReleaseDC mesmo se GetPixel lançar — sem isso,
        # vazamento acumula até estourar o limite de 10k handles GDI por processo.
        dc = ctypes.windll.user32.GetDC(0)
        try:
            color = ctypes.windll.gdi32.GetPixel(dc, int(x), int(y))
        finally:
            ctypes.windll.user32.ReleaseDC(0, dc)
        if color & 0xFFFFFFFF == _CLR_INVALID:
            raise OSError(f"o ponto ({x}, {y}) está fora da tela")
        return (color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF)

    def set_clipboard_text(self, text: str) -> bool:
        """Coloca texto Unicode no clipboard do Windows.

        windll: user32.OpenClipboard/EmptyClipboard/SetClipboardData/CloseClipboard
                + kernel32.GlobalAlloc/Lock/Unlock
        Retorna True em sucesso.
        """
        return self._write_clipboard({_CF_UNICODETEXT: text.encode("utf-16-le") + b"\x00\x00"})

    @staticmethod
    def _open_clipboard(attempts: int) -> bool:
        """Outro app pode estar com o clipboard aberto (Ditto, ClipboardFusion...): insiste."""
        for _ in range(attempts):
            if _user32.OpenClipboard(None):
                return True
            time.sleep(0.03)
        return False

    def _write_clipboard(self, contents: dict[int, bytes]) -> bool:
        """Troca o conteúdo do clipboard por {formato: dados}."""
        GMEM_MOVEABLE = 0x0002
        if not self._open_clipboard(10):
            return False
        try:
            _user32.EmptyClipboard()
            for kind, data in contents.items():
                h = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not h:
                    return False
                ptr = _kernel32.GlobalLock(h)
                if not ptr:
                    _kernel32.GlobalFree(h)
                    return False
                ctypes.memmove(ptr, data, len(data))
                _kernel32.GlobalUnlock(h)
                # SetClipboardData transfere ownership do hmem para o sistema
                if not _user32.SetClipboardData(kind, h):
                    _kernel32.GlobalFree(h)
                    return False
            return True
        finally:
            _user32.CloseClipboard()

    def save_clipboard(self) -> dict[int, bytes]:
        """O que está copiado, para devolver com restore_clipboard: texto, imagem ou arquivos."""
        text = self.get_clipboard_text()
        if text:
            return {_CF_UNICODETEXT: text.encode("utf-16-le") + b"\x00\x00"}
        contents: dict[int, bytes] = {}
        if not self._open_clipboard(5):
            return contents
        try:
            for kind in (_CF_DIB, _CF_HDROP):
                h = _user32.GetClipboardData(kind)
                ptr = _kernel32.GlobalLock(h) if h else None
                if ptr:
                    contents[kind] = ctypes.string_at(ptr, _kernel32.GlobalSize(h))
                    _kernel32.GlobalUnlock(h)
        finally:
            _user32.CloseClipboard()
        return contents

    def restore_clipboard(self, contents: dict[int, bytes]) -> bool:
        return self._write_clipboard(contents)

    def paste_text(self, text: str, preserve_clipboard: bool = True,
                    fast_mode: bool = False) -> bool:
        """Cola texto via clipboard + Ctrl+V. Instantâneo vs digitar char-by-char.

        Muito mais rápido em apps com auto-format (WhatsApp/Discord) que
        re-processam a cada caractere digitado.

        preserve_clipboard: se True, salva/restaura o conteudo anterior do
            clipboard. Quando True, o delay pos-Ctrl+V e MAIOR (150ms) pra
            garantir que o app terminou de ler antes de restaurar.
        fast_mode: se True, usa delays minimos (80ms total). Ideal pra quem
            nao se importa com perder o clipboard. Forca preserve_clipboard=False.

        Retorna False se o set_clipboard_text falhou (chamador pode fallback
        pra digitação tradicional).
        """
        if not text:
            return True
        if fast_mode:
            preserve_clipboard = False
        saved = self.save_clipboard() if preserve_clipboard else {}
        if not self.set_clipboard_text(text):
            return False
        # Delay pre-Ctrl+V: tempo do clipboard "assentar". 30ms era curto
        # demais em Discord/WhatsApp — 80ms cobre quase tudo.
        time.sleep(0.03 if fast_mode else 0.08)
        # Ctrl+V via scan code — funciona em jogos com Raw Input
        self.perform_type("key", "ctrl+v")
        # Delay pos-Ctrl+V: tempo do app LER do clipboard antes de restaurar.
        # Discord/WhatsApp/Roblox levam 80-300ms. 50ms (antigo) provocava
        # race em hotstrings sequenciais — restaurava enquanto app ainda lia.
        if preserve_clipboard:
            time.sleep(0.15)
            self.restore_clipboard(saved)
        else:
            # Sem restore, basta um pequeno gap antes de devolver o controle
            time.sleep(0.03)
        return True

    def get_clipboard_text(self) -> str:
        """Lê texto Unicode do clipboard do Windows. Retorna '' se vazio/falha.

        windll: user32.OpenClipboard / GetClipboardData(CF_UNICODETEXT) /
                CloseClipboard + kernel32.GlobalLock / GlobalUnlock
        """
        if not self._open_clipboard(5):
            return ""
        try:
            h = _user32.GetClipboardData(_CF_UNICODETEXT)
            if not h:
                return ""
            ptr = _kernel32.GlobalLock(h)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                _kernel32.GlobalUnlock(h)
        finally:
            _user32.CloseClipboard()

    def has_opencv(self) -> bool:
        """True se opencv-python (cv2) estiver instalado.

        image_click, if com imagem e condição de parada por imagem precisam dele.
        """
        try:
            import cv2  # noqa: F401
            return True
        except ImportError:
            return False

    def virtual_screen(self) -> tuple[int, int, int, int]:
        """(left, top, width, height) da área que cobre todos os monitores.

        windll: user32.GetSystemMetrics — SM_XVIRTUALSCREEN a SM_CYVIRTUALSCREEN.
        left e top são negativos com monitor à esquerda ou acima do principal.
        """
        metric = ctypes.windll.user32.GetSystemMetrics
        return metric(76), metric(77), metric(78), metric(79)

    def grab_screen(self, region: tuple[int, int, int, int] | None = None):
        """Captura (x, y, w, h) da tela como PIL.Image; None = todos os monitores.

        O pixel (0, 0) da imagem inteira corresponde a virtual_screen()[:2].
        """
        from PIL import ImageGrab
        if region is None:
            return ImageGrab.grab(all_screens=True)
        x, y, w, h = (int(v) for v in region)
        return ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)

    def find_image_on_screen(
        self,
        image_data_b64: str | None,
        threshold: float = 0.9,
        timeout_ms: int = 0,
        region: tuple[int, int, int, int] | None = None,
    ) -> tuple[int, int, int, int] | None:
        """Procura imagem template na tela. Retorna (left, top, w, h) ou None.

        timeout_ms=0 = uma única tentativa; >0 = retry até encontrar ou timeout.
        region: (x, y, w, h) limita a busca a uma área; None = todos os monitores.
        Devolve o ponto MAIS parecido, não o primeiro que passa do limite: com
        dois botões parecidos na tela, clica no certo. Requer opencv-python.
        """
        if not image_data_b64:
            return None
        if not self.has_opencv():
            return None
        template = _load_template(image_data_b64)
        if template is None:
            return None
        import cv2
        import numpy as np

        # monotonic: imune a mudanças do relógio do sistema (NTP/DST)
        deadline = time.monotonic() + max(0, timeout_ms) / 1000
        while True:
            try:
                left, top = (region or self.virtual_screen())[:2]
                screen = cv2.cvtColor(np.asarray(self.grab_screen(region).convert("RGB")),
                                      cv2.COLOR_RGB2GRAY)
                found = _locate(template, screen, max(0.5, min(1.0, threshold)))
            except Exception:
                found = None
            if found:
                height, width = template.shape
                return (found[0] + int(left), found[1] + int(top), width, height)
            if timeout_ms <= 0 or time.monotonic() >= deadline:
                return None
            time.sleep(0.1)

    def capture_region(self, x: int, y: int, w: int, h: int):
        """Igual a grab_screen, mas retorna None se a captura falhar."""
        try:
            return self.grab_screen((x, y, w, h))
        except Exception:
            return None

    def run_ocr(self, image, lang: str = "eng", whitelist: str = "") -> str:
        """Extrai texto de uma imagem PIL via Tesseract (pytesseract).

        Retorna '' se pytesseract/Tesseract indisponível ou erro de leitura.
        """
        if image is None:
            return ""
        try:
            import pytesseract
            config = ""
            if whitelist:
                # Escapa aspas pra não quebrar a config string
                safe = whitelist.replace('"', '')
                config = f'-c tessedit_char_whitelist="{safe}"'
            return pytesseract.image_to_string(image, lang=lang or "eng", config=config).strip()
        except Exception:
            return ""

    def find_text_on_screen(
        self,
        text: str,
        region: tuple[int, int, int, int] | None = None,
        match_mode: str = "contains",
        case_sensitive: bool = False,
        lang: str = "eng",
        min_confidence: int = 50,
    ) -> tuple[int, int, int, int] | None:
        """Procura `text` na tela via OCR. Retorna (x, y, w, h) ou None.

        Diferente de `find_image_on_screen`, não precisa template — só o texto
        escrito. Funciona com qualquer fonte/cor/tamanho contanto que o OCR
        consiga ler.

        region: (x, y, w, h) — limita a busca a uma região da tela. None = todos
                os monitores (mais lento, ~500ms-2s vs ~100-300ms numa região).
        match_mode: "contains" (substring) | "exact" (palavras inteiras iguais) |
                    "regex" (padrão regex)
        `text` pode ter várias palavras, desde que estejam na mesma linha da tela.
        min_confidence: Tesseract retorna -1 a 100 por palavra; descartamos
                        leituras <50% pois costumam ser lixo.

        Retorna a bounding box da MELHOR match (maior confiança), ou None se não
        achou ou pytesseract/Tesseract indisponíveis.
        """
        if not text.strip():
            return None
        try:
            import pytesseract
        except ImportError:
            return None
        try:
            img = self.grab_screen(region)
            ox, oy = (int(v) for v in (region or self.virtual_screen())[:2])
            # image_to_data retorna dict com listas paralelas:
            # text[i], left[i], top[i], width[i], height[i], conf[i]
            data = pytesseract.image_to_data(
                img, lang=lang or "eng",
                output_type=pytesseract.Output.DICT,
            )
        except Exception:
            return None

        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(text if match_mode == "regex" else
                                 r"\s+".join(map(re.escape, text.split())), flags)
        except re.error:
            return None

        # O Tesseract devolve uma entrada por palavra: junta as de cada linha
        lines: dict[tuple, list[tuple[str, int, float]]] = {}
        for i, word in enumerate(data.get("text", [])):
            word = (word or "").strip()
            try:
                conf = float(data["conf"][i])
            except (ValueError, TypeError):
                conf = -1
            if word and conf >= min_confidence:
                key = tuple(data[k][i] for k in ("block_num", "par_num", "line_num"))
                lines.setdefault(key, []).append((word, i, conf))

        best: tuple[float, list[int]] | None = None   # confiança, índices das palavras
        for words in lines.values():
            for conf, indexes in self._match_words(pattern, words, match_mode == "exact"):
                if best is None or conf > best[0]:
                    best = (conf, indexes)
        if best is None:
            return None
        left   = min(int(data["left"][i]) for i in best[1])
        top    = min(int(data["top"][i]) for i in best[1])
        right  = max(int(data["left"][i]) + int(data["width"][i]) for i in best[1])
        bottom = max(int(data["top"][i]) + int(data["height"][i]) for i in best[1])
        return (left + ox, top + oy, right - left, bottom - top)

    @staticmethod
    def _match_words(pattern: re.Pattern, words: list[tuple[str, int, float]],
                     whole: bool):
        """Gera (confiança, índices) dos trechos da linha que casam com o padrão.

        whole=True exige que o trecho comece e termine em limite de palavra.
        """
        # Palavra a palavra primeiro: um regex com ^ e $ vale para uma palavra só
        for word, i, conf in words:
            if pattern.fullmatch(word) if whole else pattern.search(word):
                yield conf, [i]
        starts, pos = [], 0
        for word, *_ in words:
            starts.append(pos)
            pos += len(word) + 1
        ends = [start + len(w[0]) for start, w in zip(starts, words)]
        for m in pattern.finditer(" ".join(w[0] for w in words)):
            if whole and (m.start() not in starts or m.end() not in ends):
                continue
            hit = [w for w, start, end in zip(words, starts, ends)
                   if start < m.end() and end > m.start()]
            if len(hit) > 1:
                yield min(conf for *_, conf in hit), [i for _, i, _ in hit]

    def has_tesseract(self) -> bool:
        """True se pytesseract conseguir invocar o binário do Tesseract."""
        try:
            import pytesseract
            pytesseract.get_tesseract_version()
            return True
        except Exception:
            return False

    def set_dark_mode(self, hwnd: int, enable: bool = True) -> None:
        """Aplica/remove barra de título escura à janela via DWM.

        windll: dwmapi.DwmSetWindowAttribute
        Atributo 20 (DWMWA_USE_IMMERSIVE_DARK_MODE): 1 = dark, 0 = light.
        """
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(   # windll: dwmapi.DwmSetWindowAttribute
                hwnd, 20, ctypes.byref(ctypes.c_int(1 if enable else 0)), 4
            )
        except Exception:
            pass

    def make_clickthrough(self, hwnd: int) -> None:
        """Torna uma janela transparente a cliques do mouse (overlay).

        windll: user32.GetWindowLongW  — lê estilo estendido da janela
        windll: user32.SetWindowLongW  — aplica WS_EX_LAYERED | WS_EX_TRANSPARENT
        GWL_EXSTYLE = -20, WS_EX_LAYERED = 0x80000, WS_EX_TRANSPARENT = 0x20
        """
        try:
            user32 = ctypes.windll.user32                 # windll
            style = user32.GetWindowLongW(hwnd, -20)      # windll: user32.GetWindowLongW (GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20)  # windll: user32.SetWindowLongW
        except Exception:
            pass
