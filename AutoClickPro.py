"""
AutoClickPro.py — Ponto de entrada.

Execute: python AutoClickPro.py             (interface Estúdio, em studio/)
         python AutoClickPro.py --classica  (interface antiga, em ui/)
         --bandeja    abre escondido, ao lado do relógio (usado ao ligar o Windows)
         --atualizado abre avisando que a atualização deu certo (usado pelo instalador)
         --fechar     fecha o app que estiver aberto (usado pelo instalador)
         --instalar-leitura pacote.zip  instala a leitura de tela que o instalador baixou
         --verificar  confere se a instalação está completa (core/selfcheck.py)
Build:   python build.py
"""
import os
import sys
import traceback

# Garante que o diretório do projeto está no sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _acquire_single_instance_lock():
    """Cria mutex nomeado do Windows. Retorna o handle (deve ficar vivo).

    Se o mutex já existir (outra instância rodando), traz a janela existente
    pra frente e encerra. Usa namespace 'Local\\' (per-session) — não exige
    privilégio admin que 'Global\\' exigiria.
    """
    import ctypes
    import ctypes.wintypes as wt

    _MUTEX_NAME = "Local\\AutoClickPro_SingleInstance"
    _ERROR_ALREADY_EXISTS = 183

    kernel32 = ctypes.windll.kernel32
    # bInitialOwner=False: só queremos checar existência, não posse
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    last_err = kernel32.GetLastError()

    # Handle NULL = falha de criação (sem permissão, OOM, etc.). Sem mutex,
    # não dá pra garantir instância única — segue sem bloquear.
    if not handle:
        return None

    if last_err != _ERROR_ALREADY_EXISTS:
        return handle  # nova instância — manter referência viva

    # ── Mutex já existe: outra instância está aberta ─────────────────────
    try:
        from studio.app import show_running_instance
        if show_running_instance():
            sys.exit(0)
    except ImportError:
        pass   # sem PySide6: só a interface antiga pode estar aberta

    user32 = ctypes.windll.user32
    found = wt.HWND(0)

    # Mantém referência viva da callback durante o EnumWindows (evita GC)
    _ENUM_PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def _enum_cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        if buf.value.startswith("AutoClick Pro"):
            found.value = hwnd
            return False
        return True

    _cb_ref = _ENUM_PROC(_enum_cb)
    user32.EnumWindows(_cb_ref, 0)

    if found.value:
        user32.ShowWindow(found.value, 9)        # SW_RESTORE
        user32.SetForegroundWindow(found.value)
    else:
        import tkinter as tk
        from tkinter import messagebox
        _r = tk.Tk(); _r.withdraw()
        messagebox.showwarning(
            "AutoClick Pro já aberto",
            "Uma instância do AutoClick Pro já está em execução.\n"
            "Feche a versão atual antes de abrir outra.",
        )
        _r.destroy()

    kernel32.CloseHandle(handle)
    sys.exit(0)


def _run() -> None:
    if "--classica" not in sys.argv:
        try:
            import PySide6.QtWidgets  # noqa: F401
        except ImportError:
            pass   # instalação incompleta: a interface antiga ainda abre
        else:
            from studio.app import run
            sys.exit(run())
    from ui.app import AutoClickPro
    AutoClickPro().mainloop()


if __name__ == "__main__":
    if "--fechar" in sys.argv:
        from studio.app import close_running_instance
        sys.exit(0 if close_running_instance() else 1)
    if "--verificar" in sys.argv:
        from core.selfcheck import run as verify
        sys.exit(verify(sys.argv[sys.argv.index("--verificar") + 1]))
    if "--instalar-leitura" in sys.argv:
        from core.screen_reader import install
        install(sys.argv[sys.argv.index("--instalar-leitura") + 1])
        sys.exit(0)
    _mutex = _acquire_single_instance_lock()

    try:
        _run()
    except Exception:
        from core.paths import ERROR_LOG_PATH
        os.makedirs(os.path.dirname(ERROR_LOG_PATH), exist_ok=True)
        with open(ERROR_LOG_PATH, "w", encoding="utf-8") as f:
            traceback.print_exc(file=f)
        raise
