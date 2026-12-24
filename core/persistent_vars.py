"""Variaveis persistentes entre execucoes de macro.

Convencao: qualquer variavel cujo nome comeca com '$' (ex: $kills, $money)
e gravada em disco a cada atualizacao e recarregada no inicio da proxima run.

Storage: profiles/persistent_vars.json — flat dict {nome: valor}.

Uso no engine:
  - MacroContext carrega via `load_all()` em __init__
  - Engine chama `save_many(values)` no maximo 1x por segundo e ao fim do macro

Falhas de IO sao silenciosas (return defaults) — persistir nunca pode
quebrar a execucao do macro.
"""
from __future__ import annotations

import json
import threading
from typing import Any

from core.files import set_aside, write_json
from core.paths import PERSISTENT_VARS_PATH

# Lock de processo unico — protege escritas concorrentes se um dia rodar
# mais de um macro ao mesmo tempo.
_LOCK = threading.Lock()


def is_persistent_name(name: str) -> bool:
    """Retorna True se o nome da variavel comeca com '$' (e portanto persiste)."""
    return bool(name) and name.startswith("$")


def _read() -> dict[str, Any]:
    """Conteúdo do arquivo; vazio se não existir ou estiver danificado (guarda uma cópia)."""
    try:
        with open(PERSISTENT_VARS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except OSError:
        return {}
    except ValueError:
        set_aside(PERSISTENT_VARS_PATH)
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict[str, Any]) -> bool:
    try:
        write_json(PERSISTENT_VARS_PATH, data)
        return True
    except (OSError, TypeError, ValueError):
        return False


def load_all() -> dict[str, Any]:
    """Carrega todas as variaveis persistentes do disco. Falha = dict vazio."""
    with _LOCK:
        return _read()


def save_all(data: dict[str, Any]) -> bool:
    """Grava o dict inteiro no disco. Retorna True se sucesso."""
    with _LOCK:
        return _write(data)


def save_one(name: str, value: Any) -> bool:
    """Atualiza uma unica variavel no arquivo, preservando as demais."""
    return is_persistent_name(name) and save_many({name: value})


def save_many(values: dict[str, Any]) -> bool:
    """Atualiza várias variáveis de uma vez, preservando as demais."""
    with _LOCK:
        return _write({**_read(), **values})


def delete_one(name: str) -> bool:
    """Remove uma variavel do arquivo. Retorna True se removeu."""
    with _LOCK:
        data = _read()
        if name not in data:
            return False
        del data[name]
        return _write(data)
