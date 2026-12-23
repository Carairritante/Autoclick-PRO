"""core/targets.py — Sistema de Alvos (Targets).

Um Alvo e uma referencia salva a um app/janela/URL pra o macro abrir/focar
sem o usuario precisar configurar wait_window+launch+key_press na mao.

Tipos:
  - app:          executavel desktop (Notepad, Spotify, etc)
  - browser_url:  uma URL especifica no navegador padrao (Discord channel, Gmail)
  - window_title: padrao de titulo de janela (qualquer app rodando que tenha
                  esse titulo aproximado — usa contains)

Fluxo de captura:
  1. Usuario clica "Capturar Alvo" no dialog
  2. App esconde-se, aguarda 3s, captura janela ativa
  3. Tenta extrair: processo, titulo da janela, e (se browser) URL ativa
  4. Mostra preview pro usuario salvar com nome amigavel

Fluxo de execucao (engine):
  1. Carrega alvo por id
  2. Tenta achar janela ja aberta — se sim, foca
  3. Se nao, lanca via subprocess.Popen (exe direto ou shell pra deeplinks/URLs)
  4. Aguarda janela aparecer (timeout configuravel)
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any
import uuid

from core.paths import PROFILES_DIR

# Caminho do arquivo de persistencia
TARGETS_PATH = os.path.join(PROFILES_DIR, "targets.json")

_user32 = ctypes.windll.user32 if os.name == "nt" else None
_kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None


# ── Dataclass ────────────────────────────────────────────────────────────────

@dataclass
class Target:
    """Um Alvo salvo: app, URL no browser, ou padrao de titulo de janela.

    Campos comuns:
      id, name, kind, created_at

    Campos por kind:
      app:          exe_path, args (lista de strings)
      browser_url:  url, browser_exe ("" = browser padrao)
      window_title: title_pattern (substring, case-insensitive)

    Campo opcional pra todos:
      title_hint: parte do titulo que ajuda a identificar a janela ja aberta
                  antes de tentar lancar de novo.
    """
    id: str = ""
    name: str = ""
    kind: str = "app"   # "app" | "browser_url" | "window_title"
    # app
    exe_path: str = ""
    args: list = field(default_factory=list)
    # browser_url
    url: str = ""
    browser_exe: str = ""   # "" = navegador padrao do sistema
    # window_title
    title_pattern: str = ""
    # comum
    title_hint: str = ""    # ajuda detectar janela ja aberta (substring)
    process_hint: str = ""  # nome do processo (chrome.exe, spotify.exe) — heuristica


# ── Manager ──────────────────────────────────────────────────────────────────

class TargetManager:
    """Gerencia lista persistente de Alvos.

    Thread-safe: lock interno protege get_all/set_all/add/remove.
    Persistencia via JSON em profiles/targets.json (atomic write).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._targets: list[Target] = []

    def load(self, path: str = TARGETS_PATH) -> None:
        if not os.path.exists(path):
            self._targets = []
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                self._targets = []
                return
            self._targets = []
            for d in data:
                known = Target.__dataclass_fields__
                kwargs = {k: v for k, v in d.items() if k in known}
                self._targets.append(Target(**kwargs))
        except (json.JSONDecodeError, OSError):
            self._targets = []

    def save(self, path: str = TARGETS_PATH) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump([asdict(t) for t in self._targets],
                       f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    def get_all(self) -> list[Target]:
        with self._lock:
            return list(self._targets)

    def get_by_id(self, tid: str) -> Target | None:
        with self._lock:
            for t in self._targets:
                if t.id == tid:
                    return t
        return None

    def add(self, target: Target) -> None:
        if not target.id:
            target.id = uuid.uuid4().hex[:12]
        with self._lock:
            self._targets.append(target)

    def update(self, target: Target) -> bool:
        """Substitui um target pelo id. Retorna True se achou."""
        with self._lock:
            for i, t in enumerate(self._targets):
                if t.id == target.id:
                    self._targets[i] = target
                    return True
        return False

    def remove(self, tid: str) -> bool:
        with self._lock:
            for i, t in enumerate(self._targets):
                if t.id == tid:
                    del self._targets[i]
                    return True
        return False


# ── Detecao de janela ativa (pra captura) ────────────────────────────────────

def get_foreground_window_info() -> dict:
    """Retorna info da janela em foco. Dict com: hwnd, title, pid, process_name.

    Em plataforma nao-Windows ou erro, retorna dict vazio.
    """
    if _user32 is None:
        return {}
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return {}
        # Titulo
        length = _user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        # PID
        pid = ctypes.c_ulong(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        # Nome do processo via OpenProcess + QueryFullProcessImageName
        process_name = ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if h:
            try:
                buf2 = ctypes.create_unicode_buffer(512)
                size = ctypes.c_ulong(512)
                if _kernel32.QueryFullProcessImageNameW(h, 0, buf2, ctypes.byref(size)):
                    process_name = os.path.basename(buf2.value)
            finally:
                _kernel32.CloseHandle(h)
        return {
            "hwnd": int(hwnd),
            "title": title,
            "pid": int(pid.value),
            "process_name": process_name,
        }
    except Exception:
        return {}


def get_browser_url_from_hwnd(hwnd: int) -> str:
    """Tenta ler a URL ativa de janela de browser via UIAutomation (Fase 2).

    Requer lib `uiautomation` instalada — sem ela, retorna "".
    Funciona em Chrome/Edge/Firefox. Outras janelas retornam "".
    """
    try:
        import uiautomation as auto  # type: ignore
    except ImportError:
        return ""
    try:
        # Cria control a partir do hwnd
        ctrl = auto.ControlFromHandle(hwnd)
        if not ctrl:
            return ""
        # Procura address bar — Edit control com nome contendo "address"/"endereco"
        # Chrome: name "Address and search bar"
        # Edge:   name "Address and search bar"
        # Firefox: name "Search with..." ou similar
        # Estrategia robusta: procura todos Edit, pega o que tem urls ou texto
        # comecando com http
        for c in ctrl.GetChildren():
            url = _scan_for_url(c, depth=0, max_depth=6)
            if url:
                return url
        return ""
    except Exception:
        return ""


def _scan_for_url(ctrl, depth: int, max_depth: int) -> str:
    """Recursivamente procura um Edit control com URL no UIAutomation tree."""
    if depth > max_depth:
        return ""
    try:
        # Tenta extrair valor se for Edit
        if hasattr(ctrl, "ControlTypeName") and ctrl.ControlTypeName == "EditControl":
            try:
                if hasattr(ctrl, "GetValuePattern"):
                    pattern = ctrl.GetValuePattern()
                    if pattern:
                        val = pattern.Value
                        if val and (val.startswith("http") or val.startswith("about:")):
                            return val
            except Exception:
                pass
        for child in ctrl.GetChildren():
            r = _scan_for_url(child, depth + 1, max_depth)
            if r:
                return r
    except Exception:
        pass
    return ""


# ── Detecao de janela ja aberta (pra execucao) ───────────────────────────────

def find_window_by_hint(title_hint: str = "", process_hint: str = "") -> int:
    """Procura uma janela aberta que case com title_hint OU process_hint.

    Retorna hwnd (>0) se achou; 0 se nao. Match e case-insensitive e usa
    substring (`in`). Se ambos estao vazios, retorna 0.
    """
    if _user32 is None or (not title_hint and not process_hint):
        return 0
    th = (title_hint or "").lower()
    ph = (process_hint or "").lower()
    found: list[int] = []

    def _cb(hwnd, _):
        if not _user32.IsWindowVisible(hwnd):
            return True
        length = _user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.lower()
        # Match por titulo
        if th and th in title:
            found.append(int(hwnd))
            return False   # para de enumerar
        # Match por processo
        if ph:
            pid = ctypes.c_ulong(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if h:
                try:
                    buf2 = ctypes.create_unicode_buffer(512)
                    size = ctypes.c_ulong(512)
                    if _kernel32.QueryFullProcessImageNameW(h, 0, buf2, ctypes.byref(size)):
                        if ph in os.path.basename(buf2.value).lower():
                            found.append(int(hwnd))
                            _kernel32.CloseHandle(h)
                            return False
                finally:
                    _kernel32.CloseHandle(h)
        return True

    cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    _user32.EnumWindows(cb_type(_cb), 0)
    return found[0] if found else 0


def focus_window(hwnd: int) -> bool:
    """Traz uma janela pra frente. Retorna True em sucesso."""
    if _user32 is None or not hwnd:
        return False
    try:
        _user32.ShowWindow(hwnd, 9)   # SW_RESTORE
        _user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


# ── Lancamento (pra execucao) ────────────────────────────────────────────────

def launch_target(target: Target) -> bool:
    """Lanca o target (app, browser_url, ou window_title).

    Retorna True se lancou (ou se janela ja existia e foi focada).
    Para window_title: nao lanca nada — so tenta focar.
    """
    # 1. Tenta achar janela ja aberta primeiro
    hwnd = find_window_by_hint(target.title_hint, target.process_hint)
    if hwnd:
        focus_window(hwnd)
        return True
    # 2. window_title nao tem como lancar — desistimos
    if target.kind == "window_title":
        return False
    # 3. Lanca por tipo
    CREATE_NO_WINDOW = 0x08000000
    try:
        if target.kind == "app":
            if not target.exe_path:
                return False
            args = [target.exe_path] + list(target.args or [])
            subprocess.Popen(args, creationflags=CREATE_NO_WINDOW)
            return True
        elif target.kind == "browser_url":
            if not target.url:
                return False
            if target.browser_exe:
                subprocess.Popen([target.browser_exe, target.url],
                                  creationflags=CREATE_NO_WINDOW)
            else:
                # Browser padrao via 'start' do cmd — funciona com http(s)
                # e deeplinks (discord:, spotify:, etc).
                subprocess.Popen(["cmd", "/c", "start", "", target.url],
                                  creationflags=CREATE_NO_WINDOW, shell=False)
            return True
    except Exception:
        return False
    return False


def wait_for_target_window(target: Target, timeout_s: float = 8.0) -> int:
    """Aguarda a janela do target aparecer apos lancamento. Retorna hwnd ou 0."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        hwnd = find_window_by_hint(target.title_hint, target.process_hint)
        if hwnd:
            focus_window(hwnd)
            return hwnd
        time.sleep(0.2)
    return 0
