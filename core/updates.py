"""Atualização do app: procura a versão nova no GitHub, baixa, confere e abre o instalador."""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

import requests

from core import paths
from core.downloads import HEADERS, RELEASES, REPO, TIMEOUT, DownloadError, fetch
from core.version import VERSION

LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
SETUP = "AutoClickPro-Setup.exe"
# Só a barra de progresso, sem perguntas; /REABRIR é nosso (installer/setup.iss)
SETUP_ARGS = ["/SILENT", "/NORESTART", "/REABRIR=1"]


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    sha256: str
    size: int
    page: str            # página da versão, para quem não usa o instalador


def _numbers(version: str) -> tuple[int, ...]:
    """"2.10.0" → (2, 10, 0); vazio se não for um número de versão."""
    return tuple(int(n) for n in version.split(".")) if re.fullmatch(r"\d+(\.\d+)*", version) else ()


def latest() -> Release | None:
    """A versão publicada, se for mais nova que esta e o instalador já estiver pronto."""
    try:
        answer = requests.get(LATEST, headers=HEADERS, timeout=TIMEOUT)
        answer.raise_for_status()
        data = answer.json()
        version = data["tag_name"].removeprefix("v")
        if _numbers(version) <= _numbers(VERSION):
            return None
        for asset in data["assets"]:
            kind, _, digest = (asset.get("digest") or "").partition(":")
            if asset["name"] == SETUP and kind == "sha256" and asset["browser_download_url"].startswith(RELEASES):
                return Release(version, asset["browser_download_url"], digest, int(asset["size"]), data["html_url"])
        return None
    except (requests.RequestException, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise DownloadError("Não consegui procurar a atualização. Confira a internet.") from exc


def _folder() -> str:
    return os.path.join(os.path.dirname(paths.PROFILES_DIR), "atualizacao")


def clean() -> None:
    """Apaga o instalador da atualização anterior."""
    shutil.rmtree(_folder(), ignore_errors=True)


def download(release: Release, on_progress: Callable[[int], None]) -> str:
    """Baixa o instalador e confere se chegou inteiro e igual ao publicado. Devolve o caminho."""
    path = os.path.join(_folder(), SETUP)
    fetch(release.url, path, release.sha256, release.size, on_progress)
    return path


def install(setup: str) -> None:
    """Abre o instalador, que espera o app fechar, atualiza e abre o app de novo."""
    # Sem isto, o instalador e o app reaberto herdariam a pasta de DLLs desta versão, que será trocada
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        subprocess.Popen([setup, *SETUP_ARGS], cwd=os.path.dirname(setup),
                         env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"})
    except OSError as exc:
        raise DownloadError("O instalador não abriu. O antivírus pode ter bloqueado.") from exc
