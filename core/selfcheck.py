"""Confere se o programa instalado tem tudo de que precisa, sem abrir a janela.

Uso: AutoClickPro.exe --verificar resultado.txt
O resultado lista cada item; o código de saída é 0 quando tudo funciona.
O GitHub roda isto no instalador antes de publicar.
"""
from __future__ import annotations

import importlib
import os
import traceback

MODULES = ["studio.window", "studio.remote", "ui.app", "keyboard", "pyautogui", "pynput.mouse", "pynput.keyboard",
           "pystray", "cv2", "mss", "qrcode", "requests", "uiautomation"]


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


def run(output: str) -> int:
    checks = [(f"módulo {name}", lambda n=name: importlib.import_module(n)) for name in MODULES]
    checks += [("arquivos do app", _files),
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
