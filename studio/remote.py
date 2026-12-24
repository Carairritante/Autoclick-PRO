"""Comandos que o celular envia pelo ntfy. A lista permitida já foi filtrada pelo cliente."""
from __future__ import annotations

import ctypes
import os
import subprocess
import threading

import keyboard

from core import paths
from core.macro_schema import MacroScript, load_script
from core.targets import focus_window
from core.windows import list_visible_windows

_NO_WINDOW = 0x08000000   # CREATE_NO_WINDOW

# comando, uso no celular, explicação
COMMANDS = [
    ("run", "/run [número ou nome]", "Iniciar o macro"),
    ("stop", "/stop", "Parar tudo"),
    ("pause", "/pause", "Pausar o macro"),
    ("resume", "/resume", "Continuar o macro"),
    ("status", "/status", "Saber o que está rodando"),
    ("screen", "/screen", "Ver a tela"),
    ("help", "/help", "Ver a lista de comandos"),
    ("lock", "/lock", "Bloquear o computador"),
    ("volume", "/volume 0 a 100, up, down ou mute", "Mudar o volume"),
    ("launch", "/launch chrome", "Abrir um programa"),
    ("window", "/window parte do título", "Trazer uma janela para a frente"),
    ("type", "/type texto", "Digitar um texto"),
    ("click", "/click X Y", "Clicar em um ponto"),
    ("sleep", "/sleep", "Suspender o computador"),
    ("shutdown", "/shutdown [segundos]", "Desligar o computador"),
    ("abort", "/abort", "Cancelar o desligamento"),
]

APPS = {
    "chrome": "start chrome", "edge": "start msedge", "firefox": "start firefox",
    "notepad": "notepad.exe", "calculator": "calc.exe", "explorer": "explorer.exe",
    "discord": "start discord:", "spotify": "start spotify:", "steam": "start steam:",
    "roblox": "start roblox-player:1",
}


_RECORDING = "⚠ O computador está gravando um macro. Termine a gravação antes."


class Remote:
    def __init__(self, app) -> None:
        self.app = app

    def reply(self, text: str, **options) -> None:
        options.setdefault("priority", 2)
        self.app.ntfy.publish_async(text, **options)

    def handle(self, cmd: str, arg: str = "") -> None:
        action = getattr(self, f"_cmd_{cmd}", None)
        if action is None:
            return
        try:
            action((arg or "").strip())
            self.app.toast.emit(f"Celular pediu: /{cmd} {arg or ''}".strip(), "info")
        except Exception as exc:
            self.reply(f"⚠ Erro no comando /{cmd}: {exc}", priority=4)
            self.app.toast.emit(f"O comando /{cmd} do celular falhou.", "error")

    # ── macro ──────────────────────────────────────────────────
    def _cmd_stop(self, _arg: str) -> None:
        app = self.app
        stopped = self._running()
        if app.macro_running:
            app.stop_macro()
        if app.clicking:
            app.stop_clicking()
        if app.typing:
            app.stop_typing()
        self.reply("⏹ Parado: " + ", ".join(stopped) if stopped else "⏹ Nada estava rodando")

    def _running(self) -> list[str]:
        app = self.app
        macro = (app.external or "macro") + (" (pausado)" if app.paused else "")
        return [name for on, name in ((app.macro_running, macro), (app.clicking, "cliques"),
                                      (app.typing, "digitação")) if on]

    def _cmd_pause(self, _arg: str) -> None:
        self._set_paused(True)

    def _cmd_resume(self, _arg: str) -> None:
        self._set_paused(False)

    def _set_paused(self, paused: bool) -> None:
        if not self.app.macro_running:
            self.reply("ℹ Nenhum macro está rodando")
            return
        if self.app.paused != paused:
            self.app.toggle_pause()
        self.reply("⏸ Macro pausado" if paused else "▶ Macro retomado")

    def _cmd_run(self, arg: str) -> None:
        app = self.app
        app._sync_runner()
        if not arg:
            if app.recording or app.preparing:
                self.reply(_RECORDING, priority=3)
            elif app.macro_running:
                self.reply("ℹ O macro já está rodando")
            elif app.start_macro():
                self.reply("▶ Macro iniciado")
            else:
                self.reply("⚠ O macro aberto ainda não tem passos.", priority=3)
            return
        slot = self._find_slot(arg)
        if slot is None:
            names = ", ".join(f"{i}: {name or '(sem nome)'}" for i, name in enumerate(app.slot_names, 1))
            self.reply(f"❌ Perfil “{arg}” não encontrado.\nDisponíveis: {names}", priority=3)
            return
        if app.recording or app.preparing:
            self.reply(_RECORDING, priority=3)
            return
        if app.macro_running:
            app.stop_macro()
        try:
            script = load_script(app.slot_path(slot))
        except (OSError, TypeError, ValueError, AttributeError):
            script = MacroScript()
        name = app.slot_label(slot)
        if app.start_macro(script, name):
            self.reply(f"▶ Iniciei: {name}")
        else:
            self.reply(f"⚠ Não consegui iniciar “{name}”. O perfil está vazio, ou a janela escolhida está fechada?", priority=3)

    def _find_slot(self, arg: str) -> int | None:
        if arg in ("1", "2", "3"):
            return int(arg)
        names = [name.strip().lower() for name in self.app.slot_names]
        return names.index(arg.lower()) + 1 if arg.lower() in names else None

    def _cmd_status(self, _arg: str) -> None:
        running = self._running()
        self.reply("📊 Rodando: " + " + ".join(running) if running else "📊 Tudo parado")

    def _cmd_screen(self, _arg: str) -> None:
        self.reply("📸 Tela do computador", attach_screenshot=True)

    def _cmd_help(self, _arg: str) -> None:
        allowed = self.app.ntfy.get_allowed_cmds()
        lines = [f"{usage}: {text.lower()}" for name, usage, text in COMMANDS if name in allowed]
        self.reply("📋 Comandos disponíveis:\n" + "\n".join(lines), title="AutoClick PRO")

    # ── computador ─────────────────────────────────────────────
    def _cmd_shutdown(self, arg: str) -> None:
        delay = max(0, int(arg)) if arg.lstrip("-").isdigit() else 30
        subprocess.Popen(["shutdown", "/s", "/t", str(delay)], creationflags=_NO_WINDOW)
        self.reply(f"⏻ Desligando em {delay} s. Cancele com /abort.", priority=4)

    def _cmd_abort(self, _arg: str) -> None:
        subprocess.Popen(["shutdown", "/a"], creationflags=_NO_WINDOW)
        self.reply("✅ Desligamento cancelado")

    def _cmd_sleep(self, _arg: str) -> None:
        def suspend() -> None:
            # Avisa antes: suspenso, não há rede. A chamada direta evita hibernar por engano.
            self.app.ntfy.publish("😴 Suspendendo o computador", priority=3)
            ctypes.windll.powrprof.SetSuspendState(False, False, False)

        threading.Thread(target=suspend, daemon=True).start()

    def _cmd_lock(self, _arg: str) -> None:
        subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"], creationflags=_NO_WINDOW)
        self.reply("🔒 Computador bloqueado")

    def _cmd_volume(self, arg: str) -> None:
        arg = arg.lower()
        if arg == "mute":
            keyboard.send("volume mute")
            self.reply("🔇 Som ligado ou desligado")
        elif arg in ("up", "+", "down", "-"):
            up = arg in ("up", "+")
            self._press_volume("up" if up else "down", 5)
            self.reply("🔊 +10%" if up else "🔉 -10%")
        elif arg.isdigit():
            level = min(100, int(arg))
            self._press_volume("down", 50)          # cada toque muda cerca de 2%
            self._press_volume("up", level // 2)
            self.reply(f"🔊 Volume em cerca de {level}%")
        else:
            self.reply("❌ Use: /volume 0 a 100, up, down ou mute", priority=3)

    @staticmethod
    def _press_volume(direction: str, times: int) -> None:
        for _ in range(times):
            keyboard.send(f"volume {direction}")

    def _cmd_launch(self, arg: str) -> None:
        from studio.controller import read_json
        extra = read_json(os.path.join(paths.PROFILES_DIR, "launch_aliases.json")) or {}
        apps = APPS | {str(k).lower(): str(v) for k, v in extra.items()}
        command = apps.get(arg.lower())
        if not command:
            self.reply(f"❌ Não conheço “{arg}”.\nDisponíveis: {', '.join(sorted(apps))}", priority=3)
            return
        subprocess.Popen(command, shell=True, creationflags=_NO_WINDOW)
        self.reply(f"🚀 Abrindo {arg}")

    def _cmd_window(self, arg: str) -> None:
        if not arg:
            self.reply("❌ Use: /window parte do título", priority=3)
            return
        for hwnd, title in list_visible_windows():
            if arg.lower() in title.lower():
                focus_window(hwnd)
                self.reply(f"🪟 Na frente: {title[:40]}")
                return
        self.reply(f"❌ Nenhuma janela com “{arg}”.", priority=3)

    def _cmd_type(self, arg: str) -> None:
        if arg:
            self.app.driver.paste_text(arg)
            self.reply(f"⌨ Digitado: {arg[:30]}{'…' if len(arg) > 30 else ''}")

    def _cmd_click(self, arg: str) -> None:
        try:
            x, y = (int(part) for part in arg.split()[:2])
        except ValueError:
            self.reply("❌ Use: /click X Y, com números inteiros", priority=3)
            return
        self.app.driver.perform_click(x, y)
        self.reply(f"🖱 Clique em {x}, {y}")
