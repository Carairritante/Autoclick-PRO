"""Leitura e gravação dos arquivos do app, sem perder dados em falhas."""
from __future__ import annotations

import json
import os
import time


def write_json(path: str, data: object) -> None:
    """Grava por completo ou não grava: um corte de energia não estraga o arquivo."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:   # antivírus ou OneDrive lendo o arquivo neste instante
            if attempt == 4:
                raise
            time.sleep(0.05)


def read_json(path: str) -> dict | None:
    """Lê um JSON; None se não existir ou estiver ilegível."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def set_aside(path: str) -> None:
    """Guarda uma cópia do arquivo ilegível, antes que o próximo salvamento o apague."""
    try:
        os.replace(path, path + ".corrompido")
    except OSError:
        pass
