"""Confere se o programa instalado tem tudo de que precisa, sem abrir a janela.

Uso: AutoClickPro.exe --verificar resultado.txt
O resultado lista cada item; o código de saída é 0 quando tudo funciona.
O GitHub roda isto no instalador antes de publicar.
"""
from __future__ import annotations

import importlib
import os
import sys
import traceback

from core import screen_reader

MODULES = ["studio.window", "studio.remote", "ui.app", "keyboard", "pyautogui", "pynput.mouse", "pynput.keyboard",
           "pystray", "mss", "qrcode", "requests", "uiautomation"]


def _files() -> None:
    from core.paths import PROJECT_ROOT
    for name in ("icon.ico", "tick.wav", "fonts/Geist-Regular.ttf"):
        path = os.path.join(PROJECT_ROOT, "assets", name)
        if not os.path.exists(path):
            raise FileNotFoundError(path)


def _read_text(lang: str, text: str) -> None:
    """Escreve `text` em uma imagem e pede para o Tesseract ler."""
    from PIL import Image, ImageDraw, ImageFont

    from core.driver import WindowsDriver
    from core.paths import PROJECT_ROOT
    font = ImageFont.truetype(os.path.join(PROJECT_ROOT, "assets", "fonts", "Geist-Regular.ttf"), 48)
    image = Image.new("RGB", (900, 120), "white")
    ImageDraw.Draw(image).text((20, 25), text, fill="black", font=font)
    found = WindowsDriver().run_ocr(image, lang)
    if found != text:
        raise ValueError(f"esperado {text!r}, lido {found!r}")


def _find_image() -> None:
    import numpy as np

    from core.driver import _locate
    screen = np.random.default_rng(1).integers(0, 255, (200, 300), np.uint8)
    found = _locate(screen[50:80, 100:140], screen, .9)
    if found != (100, 50):
        raise ValueError(f"esperado (100, 50), achado {found}")


def _nothing_loaded() -> None:
    """Abrir o app e olhar se a leitura de tela está instalada não pode carregá-la."""
    screen_reader.finds_images()      # também deixa o OpenCV ao alcance dos próximos itens
    screen_reader.reads_text()
    if "cv2" in sys.modules or "pytesseract" in sys.modules:
        raise RuntimeError("a leitura de tela foi carregada sem precisar")


def run(output: str) -> int:
    checks = [(f"módulo {name}", lambda n=name: importlib.import_module(n)) for name in MODULES]
    checks += [("arquivos do app", _files), ("leitura de tela parada", _nothing_loaded)]
    if os.path.isdir(screen_reader.FOLDER):      # opcional
        checks += [("busca de imagem", _find_image),
                   ("leitura de texto em inglês", lambda: _read_text("eng", "Game over")),
                   ("leitura de texto em português", lambda: _read_text("por", "Atenção: não há conexão"))]
    lines, failed = [], 0
    for name, check in checks:
        try:
            check()
            lines.append(f"OK     {name}")
        except Exception:
            failed += 1
            lines.append(f"FALHA  {name}\n{traceback.format_exc()}")
    with open(output, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return 1 if failed else 0
