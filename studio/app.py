"""Início do app: cria a janela e garante que só exista uma aberta."""
from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from core.version import VERSION

CHANNEL = "AutoClickPro_Mostrar"
CLOSE_CHANNEL = "AutoClickPro_Fechar"


def _call(channel: str) -> bool:
    socket = QLocalSocket()
    socket.connectToServer(channel)
    return socket.waitForConnected(500)


def _listen(window, channel: str, action) -> None:
    """Executa `action` quando outro processo chamar `channel`."""
    server = QLocalServer(window)
    QLocalServer.removeServer(channel)      # sobra de um fechamento forçado
    server.newConnection.connect(lambda: (server.nextPendingConnection().close(), action()))
    server.listen(channel)


def close_running_instance() -> bool:
    """Pede para o app aberto salvar e fechar. False se nenhum respondeu."""
    return _call(CLOSE_CHANNEL)


def show_running_instance() -> bool:
    """Pede para o app que já está aberto aparecer, mesmo escondido na bandeja."""
    if sys.platform == "win32":
        ctypes.windll.user32.AllowSetForegroundWindow(-1)   # senão o Windows só pisca o ícone
    return _call(CHANNEL)


def run() -> int:
    # O Qt precisa ligar o suporte a telas de alta resolução antes de o pyautogui
    # tentar a versão antiga: por isso a janela só é importada depois do QApplication.
    qt = QApplication.instance() or QApplication(sys.argv)
    qt.setApplicationName("AutoClick Pro")
    qt.setQuitOnLastWindowClosed(False)
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AutoClickPro")
    qt.setStyle("Fusion")

    from studio.controller import Controller
    from studio.theme import load_fonts
    from studio.window import Window

    load_fonts()
    controller = Controller()
    window = Window(controller)
    controller.start()
    hidden = "--bandeja" in sys.argv and window.tray.isSystemTrayAvailable()
    if not hidden:
        window.show()

    _listen(window, CHANNEL, window.bring_back)
    _listen(window, CLOSE_CHANNEL, window.quit)

    def after_open() -> None:
        window.welcome()
        if "--atualizado" in sys.argv:
            controller.toast.emit(f"Pronto! Agora você tem a versão {VERSION}.", "success")
        missing = controller.missing_dependencies()
        if missing:
            controller.toast.emit("Falta instalar: " + ", ".join(missing), "warning")

    if not hidden:
        QTimer.singleShot(400, after_open)
    return qt.exec()
