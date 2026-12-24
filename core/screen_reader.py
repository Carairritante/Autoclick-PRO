"""Leitura de tela: o OpenCV (achar imagens) e o Tesseract (ler textos).

São grandes e só alguns macros usam. Por isso o instalador não os traz: quem quiser
baixa na instalação ou quando for usar, e eles ficam na pasta leitura\\ do app.
Nada daqui é carregado ao abrir o app, só na primeira vez que um macro lê a tela.
"""
from __future__ import annotations

import functools
import glob
import importlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass

from core import paths
from core.downloads import RELEASES, DownloadError, fetch
from core.version import VERSION

FOLDER = os.path.join(paths.APP_DIR, "leitura")
PACKAGE = "AutoClickPro-Leitura.zip"
INFO_PATH = os.path.join(paths.PROJECT_ROOT, "leitura.json")     # gravado por build.py


@dataclass(frozen=True)
class Package:
    sha256: str
    size: int


def package() -> Package | None:
    """O que baixar. None quando o app roda pelo Python: lá quem instala é o requirements.txt."""
    try:
        with open(INFO_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return Package(data["sha256"], int(data["size"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ── o que já está neste computador ─────────────────────────────
def finds_images() -> bool:
    """O OpenCV está instalado? Só olha os arquivos, sem carregar nada."""
    if os.path.isdir(FOLDER) and FOLDER not in sys.path:
        sys.path.append(FOLDER)
    try:
        return importlib.util.find_spec("cv2") is not None
    except ValueError:
        return False


def _find_tesseract() -> str:
    """Caminho do tesseract.exe com mais idiomas; no empate, o do app. Vazio se não houver."""
    places = [os.path.join(FOLDER, "tesseract"), r"C:\Program Files\Tesseract-OCR",
              r"C:\Program Files (x86)\Tesseract-OCR",
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "AutoClickPro", "tesseract")]
    found = [path for path in (os.path.join(place, "tesseract.exe") for place in places) if os.path.exists(path)]
    return max(found, default="",
               key=lambda path: len(glob.glob(os.path.join(os.path.dirname(path), "tessdata", "*.traineddata"))))


def reads_text() -> bool:
    """O Tesseract está instalado? Só procura o programa, sem abrir."""
    return bool(_find_tesseract() or shutil.which("tesseract"))


@functools.lru_cache(maxsize=1)
def tesseract():
    """O módulo pytesseract, já apontando para o Tesseract encontrado."""
    import pytesseract
    program = _find_tesseract()
    if program:
        pytesseract.pytesseract.tesseract_cmd = program
    return pytesseract


# ── baixar ─────────────────────────────────────────────────────
def download(on_progress: Callable[[int], None]) -> None:
    """Baixa e instala. Falha com DownloadError."""
    wanted = package()
    if wanted is None:
        raise DownloadError("Nesta instalação, use: pip install -r requirements.txt")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = os.path.join(folder, PACKAGE)
        fetch(f"{RELEASES}v{VERSION}/{PACKAGE}", path, wanted.sha256, wanted.size, on_progress)
        try:
            install(path)
        except (OSError, zipfile.BadZipFile) as exc:
            raise DownloadError("Não consegui instalar a leitura de tela. O antivírus pode ter bloqueado.") from exc


def install(zip_path: str) -> None:
    """Coloca o conteúdo do pacote em leitura\\, de uma vez só: nunca fica pela metade."""
    fresh = FOLDER + ".novo"
    shutil.rmtree(fresh, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as package_file:
        package_file.extractall(fresh)
    shutil.rmtree(FOLDER, ignore_errors=True)
    for attempt in range(10):
        try:
            os.rename(fresh, FOLDER)
            break
        except PermissionError:          # o antivírus ainda está olhando os arquivos novos
            if attempt == 9:
                raise
            time.sleep(.5)
    importlib.invalidate_caches()
    tesseract.cache_clear()
