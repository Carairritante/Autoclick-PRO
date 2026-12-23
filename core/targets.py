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
  3. Se nao, abre pelo Windows (exe, atalho, URL ou deeplink)
  4. Aguarda janela aparecer (timeout configuravel)
"""
from __future__ import annotations

import ctypes
import json
import ntpath
import os
import re
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Callable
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
        except (ValueError, OSError, TypeError, AttributeError):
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

def _window_title(hwnd: int) -> str:
    length = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def _process_path(hwnd: int) -> str:
    """Caminho do executável dono da janela, ou "" se o Windows não informar."""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    pid = ctypes.c_ulong(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(1024)
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _kernel32.CloseHandle(h)


def get_foreground_window_info() -> dict:
    """Info da janela em foco: hwnd, title, process_name e exe_path.

    Em plataforma nao-Windows ou erro, retorna dict vazio.
    """
    if _user32 is None:
        return {}
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return {}
        path = _process_path(hwnd)
        return {
            "hwnd": int(hwnd),
            "title": _window_title(hwnd),
            "process_name": ntpath.basename(path),
            "exe_path": path,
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
                        if val and val.startswith(("http", "about:")):
                            return val
                        # O Chrome mostra o endereço sem o "https://"
                        if val and re.fullmatch(r"[\w-]+(\.[\w-]+)+(:\d+)?([/?#]\S*)?", val):
                            return f"https://{val}"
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

# Um mesmo processo hospeda programas diferentes: só o título distingue
_SHARED_PROCESSES = {"explorer.exe", "applicationframehost.exe"}


def find_target_window(target: Target) -> int:
    """hwnd da janela já aberta do alvo, ou 0.

    A preferência é título e processo juntos. Para apps, basta o processo, porque
    o título muda com o uso (música, documento). Para páginas não basta: qualquer
    aba do navegador passaria pela página procurada.
    """
    if _user32 is None:
        return 0
    title = (target.title_hint or target.title_pattern or "").lower()
    process = (target.process_hint or ntpath.basename(target.exe_path)).lower()
    if target.kind == "window_title":
        process = ""
    if not title and (not process or target.kind == "browser_url"):
        return 0
    by_process_alone = target.kind == "app" and process and process not in _SHARED_PROCESSES
    exact: list[int] = []
    same_app: list[int] = []

    def _cb(hwnd, _):
        if not _user32.IsWindowVisible(hwnd):
            return True
        name = _window_title(hwnd).lower()
        if not name or process and process not in ntpath.basename(_process_path(hwnd)).lower():
            return True
        if title in name:
            exact.append(int(hwnd))
            return False   # para de enumerar
        same_app.append(int(hwnd))
        return True

    cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    _user32.EnumWindows(cb_type(_cb), 0)
    if exact:
        return exact[0]
    return same_app[0] if same_app and by_process_alone else 0


def focus_window(hwnd: int) -> bool:
    """Traz uma janela pra frente. Retorna True se ela ficou mesmo em foco."""
    if _user32 is None or not hwnd:
        return False
    try:
        # Só se minimizada: SW_RESTORE também tira a janela do modo maximizado
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 9)   # SW_RESTORE
        _user32.SetForegroundWindow(hwnd)
        if _user32.GetForegroundWindow() != hwnd:
            # O Windows só deixa trocar o foco quem recebeu a última entrada do
            # usuário. Ligar-se à thread da janela atual dá essa permissão.
            current = _user32.GetWindowThreadProcessId(_user32.GetForegroundWindow(), None)
            mine = _kernel32.GetCurrentThreadId()
            if _user32.AttachThreadInput(mine, current, True):
                try:
                    _user32.BringWindowToTop(hwnd)
                    _user32.SetForegroundWindow(hwnd)
                finally:
                    _user32.AttachThreadInput(mine, current, False)
        return _user32.GetForegroundWindow() == hwnd
    except Exception:
        return False


# ── Lancamento (pra execucao) ────────────────────────────────────────────────

def _shell_open(what: str, args: list | None = None) -> None:
    """Abre como um duplo clique no Explorer: .exe, atalho, documento ou URL.

    Programas que pedem administrador mostram o aviso do Windows, e o app inicia
    na própria pasta (jogos costumam depender disso).
    """
    if "://" in what:
        os.startfile(what)
    else:
        os.startfile(what, "open", subprocess.list2cmdline(args or []),
                     ntpath.dirname(what) or None)


def launch_target(target: Target) -> bool:
    """Lanca o target (app, browser_url, ou window_title).

    Retorna True se lancou (ou se janela ja existia e foi focada).
    Para window_title: nao lanca nada — so tenta focar.
    """
    hwnd = find_target_window(target)
    if hwnd:
        focus_window(hwnd)
        return True
    try:
        if target.kind == "app" and target.exe_path:
            _shell_open(target.exe_path, list(target.args or []))
        elif target.kind == "browser_url" and target.url:
            if target.browser_exe:
                _shell_open(target.browser_exe, [target.url])
            else:
                _shell_open(target.url)
        else:
            return False
        return True
    except OSError:
        return False


def wait_for_target_window(target: Target, timeout_s: float = 8.0,
                           keep_waiting: Callable[[], bool] = lambda: True) -> int:
    """Aguarda a janela do target aparecer apos lancamento. Retorna hwnd ou 0.

    keep_waiting: consultado a cada tentativa; False encerra a espera.
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline and keep_waiting():
        hwnd = find_target_window(target)
        if hwnd:
            focus_window(hwnd)
            return hwnd
        time.sleep(0.2)
    return 0
