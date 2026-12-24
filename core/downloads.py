"""Baixa arquivos das versões publicadas no GitHub e confere se chegaram inteiros."""
from __future__ import annotations

import hashlib
import os
from collections.abc import Callable

import requests

REPO = "Carairritante/Autoclick-PRO"
RELEASES = f"https://github.com/{REPO}/releases/download/"
HEADERS = {"User-Agent": "AutoClickPro"}
TIMEOUT = (10, 30)          # segundos para conectar e para cada leitura


class DownloadError(Exception):
    """Falha com uma mensagem pronta para mostrar."""


def fetch(url: str, path: str, sha256: str, size: int, on_progress: Callable[[int], None]) -> None:
    """Baixa `url` para `path`, avisando a porcentagem. Se algo der errado, não deixa o arquivo para trás."""
    found, received, shown = hashlib.sha256(), 0, 0
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with requests.get(url, headers=HEADERS, timeout=TIMEOUT, stream=True) as answer, open(path, "wb") as f:
            answer.raise_for_status()
            for chunk in answer.iter_content(256 * 1024):
                f.write(chunk)
                found.update(chunk)
                received += len(chunk)
                percent = min(100, received * 100 // max(1, size))
                if percent != shown:
                    shown = percent
                    on_progress(percent)
        if found.hexdigest() != sha256:
            raise DownloadError("O download chegou com defeito e foi descartado. Tente de novo.")
    except requests.RequestException as exc:
        _discard(path)
        raise DownloadError("O download falhou. Confira a internet e tente de novo.") from exc
    except OSError as exc:
        _discard(path)
        raise DownloadError("Não consegui salvar o download. Veja se há espaço no disco.") from exc
    except DownloadError:
        _discard(path)
        raise


def _discard(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
