"""Estado do app e ligação com o motor (core/), sem nenhum widget.

As telas leem os dados daqui, chamam métodos daqui e se atualizam pelos sinais.
O motor chama de volta em outras threads: `post` traz tudo para a da interface.
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import fields

import keyboard
import pyautogui
from PySide6.QtCore import QObject, QTimer, Signal

from core import multi_roblox, paths, screen_reader, updates
from core.downloads import DownloadError
from core.driver import WindowsDriver
from core.engine import MacroRunner
from core.files import read_json, set_aside, write_json
from core.hotstrings import HotstringManager
from core.macro_schema import (MacroScript, MacroStep, StopCondition, UIProfile, load_script, macrostep_from_dict,
                               macrostep_to_dict, profile_to_dict, rep_settings, script_from_dict,
                               stop_cond_from_dict, stop_cond_to_dict, ui_from_dict)
from core.ntfy_client import NtfyClient
from core.recorder import HAS_PYNPUT, MacroRecorder
from core.scheduler import ScheduleRule, SchedulerWorker
from core.targets import TargetManager
from core.version import VERSION
from studio.hotkeys import Hotkeys, KeyListener
from studio.review import Issue, review

pyautogui.FAILSAFE = True   # mouse no canto superior esquerdo = parada de emergência
pyautogui.PAUSE = 0

HOTKEYS = [("hk_clk", "Começar a clicar"), ("hk_key", "Começar a digitar"), ("hk_macro", "Executar o macro"),
           ("hk_pause", "Pausar o macro"), ("hk_rec", "Gravar o macro"), ("hk_stop", "Parar tudo")]
TYPING_KEYS = {"space", "enter", "backspace", "tab", "delete", "up", "down", "left", "right", "home", "end",
               "ctrl", "alt", "shift", "win"}
DEFAULT_COMMANDS = {"stop", "pause", "resume", "run", "status", "screen", "help"}


def number(value: object, kind: type = int, default: float = 0) -> float:
    """Converte o texto de um campo, tolerando vazio, vírgula e casas decimais."""
    try:
        return kind(float(str(value).strip().replace(",", ".") or default))
    except (ValueError, OverflowError):
        return default


class Controller(QObject):
    _call = Signal(object)
    running_changed = Signal()             # clicar, digitar, macro ou gravação começou ou parou
    script_changed = Signal()              # perfil carregado: as telas releem tudo
    steps_changed = Signal()
    stops_changed = Signal()
    prefs_changed = Signal()
    listening_changed = Signal(bool)       # esperando o usuário apertar a tecla que quer usar
    hotstrings_changed = Signal()
    schedule_changed = Signal()
    phone_changed = Signal()
    step_active = Signal(int)              # passo em execução; -1 quando nenhum
    variable_changed = Signal(str, str)
    variables_cleared = Signal()
    countdown = Signal(str, int)           # texto e segundos restantes; 0 encerra
    typing_status = Signal(str)
    activity = Signal(str, str)            # mensagem do celular e o que foi feito
    toast = Signal(str, str)               # texto e nível: info, success, warning, error
    tray_note = Signal(str, str)           # aviso na bandeja: texto e título
    update_changed = Signal()              # saiu versão nova ou o download andou
    reader_changed = Signal()              # o download da leitura de tela andou, terminou ou falhou
    update_started = Signal()              # o instalador abriu: hora de fechar o app

    AUTOSAVE_MS = 15_000
    UNDO_MAX = 50
    MAKE_WAY_S = 1.2             # do app sumir até o primeiro passo
    UPDATE_CHECK_MS = 12 * 3_600_000

    def __init__(self) -> None:
        super().__init__()
        self._call.connect(lambda fn: fn())
        self.driver = WindowsDriver()
        self.runner = MacroRunner(self.driver)
        self.recorder = MacroRecorder()
        self.hotstrings = HotstringManager(self.driver)
        self.scheduler = SchedulerWorker()
        self.ntfy = NtfyClient(self.driver)
        self.targets = TargetManager()

        self.script = MacroScript(type_paste=True)
        self.prefs = UIProfile()
        self.steps: list[MacroStep] = []
        self.stops: list[StopCondition] = []
        self.slot_names = ["", "", ""]
        self.use_target = False
        self.target_hwnd, self.target_title = 0, ""
        self.step_by_step = False

        self.clicking = self.typing = self.macro_running = False
        self.recording = self.preparing = False
        self.external = ""                 # nome do perfil executado sem abrir no editor
        self._click_start = 0.0
        self.overlay_pos: tuple[int, int] | None = None
        self.variables: dict[str, str] = {}
        self._fresh: dict[str, tuple[Callable, tuple]] = {}   # avisos do motor à espera da interface
        self._fresh_lock = threading.Lock()
        self.phone_status = "disconnected"   # ou connecting, connected
        self._undo: list[list[MacroStep]] = []
        self._debug: threading.Event | None = None
        self._run_id = self._click_run = self._type_run = 0
        self._stopped_by = ""
        self._notify_done = False
        self._hotstrings_before_rec = False
        self._last_session: dict | None = None
        self._session_error = ""
        self.hotkeys = Hotkeys()
        self._listener: KeyListener | None = None
        self._waiting = 0                  # contagem antes de começar pelo botão; 0 quando não há
        self._waits = 0
        self._holding = False              # clicando só enquanto a tecla está apertada
        # A janela troca estes dois: mostrar os avisos do macro e sair da frente dele.
        # Cada um diz se fez o que foi pedido.
        self.show_issues: Callable[[list[Issue]], bool] = lambda issues: False
        self.make_way: Callable[[], bool] = lambda: False
        self._accepted: set[Issue] = set()
        self.release: updates.Release | None = None      # versão mais nova que esta
        self.update_progress: int | None = None          # % baixada; None fora de uma atualização
        self.reader_progress: int | None = None          # % baixada da leitura de tela; None quando parada
        self.reader_error = ""
        self._update_timer = QTimer(self, interval=self.UPDATE_CHECK_MS)
        self._update_timer.timeout.connect(self.look_for_updates)
        self._stop_after = QTimer(self, singleShot=True)
        self._stop_after.timeout.connect(self.stop_clicking)
        self._autosave = QTimer(self, interval=self.AUTOSAVE_MS)
        self._autosave.timeout.connect(self.save_session)

    # ─────────────────────────────────────────────────────────────
    # Início e fim
    # ─────────────────────────────────────────────────────────────
    def start(self) -> None:
        """Carrega o que estava salvo e liga os serviços."""
        from studio.remote import Remote
        os.makedirs(paths.PROFILES_DIR, exist_ok=True)
        self.remote = Remote(self)
        self.ntfy.load(paths.NTFY_CONFIG_PATH)
        if not self.ntfy.chose_cmds:
            self.ntfy.set_allowed_cmds(set(DEFAULT_COMMANDS))
        self.ntfy.on_command = lambda cmd, arg: self.post(lambda: self.remote.handle(cmd, arg))
        self.ntfy.on_status_change = lambda status: self.post(lambda: self._set_phone_status(status))
        self.ntfy.on_activity = lambda msg, status: self.post(lambda: self.activity.emit(msg, status))
        self.ntfy.on_pc_notify = lambda msg, title: self.post(lambda: self.tray_note.emit(msg, title))
        self.hotstrings.load(paths.HOTSTRINGS_PATH)
        self.hotstrings.on_expand = lambda trigger: self.post(lambda: self._on_expand(trigger))
        self.targets.load(paths.TARGETS_PATH)
        self.scheduler.load(paths.SCHEDULER_PATH)
        self.scheduler.on_fire = lambda rule: self.post(lambda: self.fire_rule(rule))
        self._restore_session()
        self.bind_hotkeys()
        if self.prefs.hotstrings_on:
            self.set_hotstrings_on(True)
        if self.prefs.phone_on and self.ntfy.has_topic():
            self.set_phone_on(True)
        self.scheduler.start()
        self._autosave.start()
        if paths.INSTALLED:
            QTimer.singleShot(4000, self, self.look_for_updates)
            self._update_timer.start()

    def shutdown(self) -> None:
        """Para tudo e salva. Uma falha não impede as seguintes."""
        self._autosave.stop()
        self._update_timer.stop()
        if self.recording:
            self.stop_recording()
        self.stop_all()
        self.save_session()
        for stop in (self.hotstrings.stop, self.ntfy.stop, self.scheduler.stop, keyboard.unhook_all,
                     multi_roblox.disable):
            try:
                stop()
            except Exception:
                pass

    def post(self, fn: Callable[[], None]) -> None:
        """Executa `fn` na thread da interface."""
        self._call.emit(fn)

    def _post_latest(self, key: str, fn: Callable, *args) -> None:
        """Como `post`, mas guarda só o aviso mais novo de cada `key`.

        Um macro rápido muda de passo milhares de vezes por segundo. Uma fila com
        todos esses avisos travaria a tela e atrasaria o Parar.
        """
        with self._fresh_lock:
            waiting = bool(self._fresh)
            self._fresh[key] = (fn, args)
        if not waiting:
            self.post(self._deliver_latest)

    def _deliver_latest(self) -> None:
        with self._fresh_lock:
            fresh, self._fresh = self._fresh, {}
        for fn, args in fresh.values():
            fn(*args)

    @property
    def simultaneous(self) -> bool:
        return self.script.simultaneous

    @simultaneous.setter
    def simultaneous(self, on: bool) -> None:
        self.script.simultaneous = on

    @property
    def record_keyboard(self) -> bool:
        return self.prefs.record_keyboard

    @record_keyboard.setter
    def record_keyboard(self, on: bool) -> None:
        self.prefs.record_keyboard = on

    def _when_current(self, counter: str, fn: Callable[[], None]) -> Callable[[], None]:
        """Aviso do motor que só vale para a execução que começa agora, não para a próxima."""
        setattr(self, counter, getattr(self, counter) + 1)
        run = getattr(self, counter)
        return lambda: self.post(lambda: fn() if run == getattr(self, counter) else None)

    # ─────────────────────────────────────────────────────────────
    # Clicar
    # ─────────────────────────────────────────────────────────────
    def interval_ms(self) -> int:
        s = self.script
        total = (number(s.interval_h, float) * 3_600_000 + number(s.interval_m, float) * 60_000
                 + number(s.interval_s, float) * 1000 + number(s.interval_ms, float))
        return max(1, int(total))

    def set_interval(self, ms: int) -> None:
        s = self.script
        s.interval_h, s.interval_m, s.interval_s, s.interval_ms = "0", "0", "0", str(max(1, ms))

    @property
    def clicks(self) -> int:
        """Cliques da última execução. O motor conta; a tela lê no próprio ritmo."""
        return self.runner.get_click_loop().clicks

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._click_start if self._click_start else 0.0

    # Começar pelo botão: o mouse e o cursor de texto ainda estão nesta janela,
    # então espera a pessoa ir até o lugar certo. Pela tecla, começa na hora.
    WAIT_S = 3

    @property
    def waiting(self) -> bool:
        return bool(self._waiting)

    def _wait_then(self, text: str, start: Callable[[], None]) -> None:
        self._waits += 1
        turn = self._waiting = self._waits

        def begin() -> None:
            self._waiting = 0
            start()
            self.running_changed.emit()

        self.running_changed.emit()
        self.count_down(text, self.WAIT_S, begin, lambda: self._waiting == turn)

    def cancel_wait(self) -> None:
        if self._waiting:
            self._waiting = 0
            self.countdown.emit("", 0)
            self.running_changed.emit()

    def click_button(self) -> None:
        """Botão Começar da tela Clicar."""
        if self.waiting:
            self.cancel_wait()
        elif self.hold_mode and not self.clicking:
            key = self.prefs.hk_clk.upper()
            self.toast.emit(f"Segure {key} no lugar em que quer clicar." if key else
                            "Escolha em Ajustes a tecla de “Começar a clicar”.", "warning")
        elif self.clicking or self.script.pos_mode != "cursor":
            self.toggle_clicking()
        else:                              # sem a espera, o primeiro clique cairia no próprio botão Parar
            self._wait_then("Leve o mouse até o lugar", self.start_clicking)

    def type_button(self) -> None:
        """Botão Começar da tela Digitar. Com espera configurada, o motor já conta o tempo."""
        s = self.script
        if self.waiting:
            self.cancel_wait()
        elif self.typing or not s.type_text or number(s.type_delay, float, 0.0) > 0:
            self.toggle_typing()
        else:
            self._wait_then("Clique onde o texto deve entrar", self.start_typing)

    def toggle_clicking(self) -> None:
        self.cancel_wait()
        self.stop_clicking() if self.clicking else self.start_clicking()

    @property
    def hold_mode(self) -> bool:
        return self.script.rep_mode == "hold"

    def click_key(self) -> None:
        """Tecla de clicar: liga e desliga, ou clica só enquanto está apertada."""
        self.toggle_clicking()
        self._holding = self.clicking and self.hold_mode

    def click_key_up(self) -> None:
        if self._holding:
            self.stop_clicking()

    def start_clicking(self) -> None:
        s = self.script
        if s.pos_mode == "sequence" and not s.seq_positions:
            self.toast.emit("Adicione pelo menos um ponto à lista.", "warning")
            return
        if self._still_recording() or not self._target_ready():
            return
        if self.typing:
            self.stop_typing()
        self._click_start = time.monotonic()
        self.overlay_pos = None
        loop = self.runner.get_click_loop()
        loop.configure(
            interval_ms=self.interval_ms(),
            button=s.mouse_button,
            double=s.click_type == "double",
            burst=max(1, number(s.burst, default=1)),
            pos_mode=s.pos_mode,
            pos_x=number(s.pos_x),
            pos_y=number(s.pos_y),
            seq_positions=copy.deepcopy(s.seq_positions),
            simultaneous=self.simultaneous,
            target_hwnd=self.target_hwnd if self.use_target else 0,
            humanize=bool(s.humanize),
            humanize_pct=number(s.humanize_pct, float, 10.0),
            jitter=bool(s.jitter),
            jitter_px=number(s.jitter_px, default=5),
            rep_mode="count" if s.rep_mode == "count" else "infinite",
            rep_count=max(1, number(s.rep_count, default=1)),
            sound_enabled=self.prefs.sound,
            on_overlay_update=self._note_position,
            on_stop=self._when_current("_click_run", self.stop_clicking),
            on_play_sound=self.play_tick,
            on_warning=self._engine_warning,
        )
        self.clicking = True
        if s.rep_mode == "time":
            seconds = min(2_000_000, max(1, number(s.rep_seconds, default=60)))   # o QTimer vai até 24 dias
            self._stop_after.start(seconds * 1000)
        loop.start()
        self.running_changed.emit()

    def _still_recording(self) -> bool:
        if self.recording or self.preparing:
            self.toast.emit("Termine a gravação antes de começar.", "warning")
            return True
        return False

    def _target_ready(self) -> bool:
        """Confere a janela escolhida e a procura de novo se o programa foi reaberto."""
        if not self.use_target:
            return True
        hwnd = self.driver.find_window(self.target_hwnd, self.target_title)
        if not hwnd:
            self.toast.emit(f"A janela “{self.target_title or 'escolhida'}” não está aberta.", "warning")
            return False
        self.target_hwnd = hwnd
        return True

    def _engine_warning(self, text: str) -> None:
        """Falha que não para o motor; pode vir de outra thread."""
        self.post(lambda: self.toast.emit(text, "warning"))

    def _note_position(self, x: int, y: int) -> None:
        self.overlay_pos = (x, y)

    def stop_clicking(self) -> None:
        self._stop_after.stop()
        self.runner.get_click_loop().stop()
        self._holding = False
        if self.clicking:
            self.clicking = False
            self.running_changed.emit()

    def play_tick(self) -> None:
        try:
            import winsound
            path = os.path.join(paths.PROJECT_ROOT, "assets", "tick.wav")
            if os.path.exists(path):
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            else:
                winsound.Beep(880, 20)
        except Exception:   # sem placa de som, o clique continua
            pass

    # ─────────────────────────────────────────────────────────────
    # Digitar
    # ─────────────────────────────────────────────────────────────
    def toggle_typing(self) -> None:
        self.cancel_wait()
        self.stop_typing() if self.typing else self.start_typing()

    def start_typing(self) -> None:
        s = self.script
        if not s.type_text:
            self.toast.emit("Escreva um texto antes de começar.", "warning")
            return
        if self._still_recording():
            return
        if self.clicking:
            self.stop_clicking()
        interval = max(0, number(s.type_interval, default=50))
        loop = self.runner.get_type_loop()
        loop.configure(
            text=s.type_text,
            interval_ms=interval,
            interval_max_ms=max(interval, number(s.type_interval_max, default=interval)),
            rep_mode=s.type_rep_mode,
            rep_count=max(1, number(s.type_rep_count, default=1)),
            delay_s=max(0.0, number(s.type_delay, float, 0.0)),
            paste_mode=bool(s.type_paste),
            press_enter=bool(s.type_enter),
            on_status=lambda msg: self.post(lambda: self.typing_status.emit(msg)),
            on_stop=self._when_current("_type_run", self.stop_typing),
        )
        self.typing = True
        loop.start()
        self.running_changed.emit()

    def stop_typing(self) -> None:
        self.runner.get_type_loop().stop()
        if self.typing:
            self.typing = False
            self.running_changed.emit()

    # ─────────────────────────────────────────────────────────────
    # Macro: execução
    # ─────────────────────────────────────────────────────────────
    @property
    def paused(self) -> bool:
        return self.macro_running and bool(self.runner.get_sequential_runner().is_paused)

    def toggle_macro(self) -> None:
        self._sync_runner()
        if self.macro_running:
            self.stop_macro()
            return
        issues = [] if self.recording or self.preparing else [i for i in review(self) if i not in self._accepted]
        if issues and (not self._target_ready() or self.show_issues(issues)):
            return
        if self.start_macro() and issues:      # pela tecla, com o app escondido: avisa sem atrapalhar
            more = f" E mais {len(issues) - 1}." if len(issues) > 1 else ""
            self.toast.emit(f"{issues[0].text}{more}", "warning")

    def run_anyway(self, issues: list[Issue]) -> None:
        """Executa mesmo com estes avisos, que não voltam a aparecer até o app fechar."""
        self._accepted.update(issues)
        if not self.macro_running:
            self.start_macro()

    def run_without_reader(self) -> None:
        """Executa sem a leitura de tela. Os outros avisos, se houver, ainda aparecem."""
        self._accepted.update(issue for issue in review(self) if issue.reader)
        if not self.macro_running:
            self.toggle_macro()

    def _sync_runner(self) -> None:
        """Se o motor já terminou sem avisar, não deixa o botão preso em "Parar"."""
        if self.macro_running and not self.runner.get_sequential_runner().is_running:
            self.macro_running = False

    def start_macro(self, script: MacroScript | None = None, name: str = "") -> bool:
        """Executa o macro do editor ou, com `script`, um perfil salvo sem abri-lo."""
        external = script is not None
        if external:
            steps = [macrostep_from_dict(d) for d in script.macro_steps]
            stops = [stop_cond_from_dict(d) for d in script.stop_conditions]
        else:
            script = self.script
            steps, stops = copy.deepcopy(self.steps), copy.deepcopy(self.stops)
        if not steps:
            self.toast.emit("O macro ainda não tem passos.", "warning")
            return False
        if self._still_recording() or not self._target_ready():
            return False
        if self.clicking:
            self.stop_clicking()
        if self.typing:
            self.stop_typing()

        count, loop_delay, speed = rep_settings(script)
        self._run_id += 1
        run = self._run_id
        self._notify_done, self._stopped_by = bool(script.macro_notify_done), ""
        self._debug = threading.Event() if self.step_by_step and not external else None
        self.variables.clear()
        self.variables_cleared.emit()

        def current(fn: Callable, *args) -> None:
            self.post(lambda: fn(*args) if run == self._run_id else None)

        def latest(key: str, fn: Callable, *args) -> None:
            self._post_latest(key, lambda: fn(*args) if run == self._run_id else None)

        # Um passo de cada vez precisa do botão “Próximo passo” à vista
        away = self.prefs.hide_on_run and self._debug is None and self.make_way()
        self.runner.get_sequential_runner().start(
            steps=steps, repeat_count=count, loop_delay_ms=loop_delay,
            on_step=None if external else lambda i: latest("passo", self.step_active.emit, i),
            on_stop=lambda: current(self.stop_macro),
            target_hwnd=self.target_hwnd if self.use_target else 0,
            speed=speed, step_event=self._debug,
            on_variable_change=lambda n, v: latest(f"variável {n}", self._on_variable, n, v),
            stop_conditions=stops,
            on_stop_condition=lambda why: current(self._on_condition, why),
            on_warning=self._engine_warning,
            start_delay_s=self.MAKE_WAY_S if away else 0.0)
        self.macro_running = True
        self.external = name if external else ""
        self.running_changed.emit()
        self._event("macro_started")
        return True

    def stop_macro(self) -> None:
        self.runner.get_sequential_runner().stop()
        if not self.macro_running:
            return
        self.macro_running = False
        self._run_id += 1
        self._debug = None
        why, self._stopped_by = self._stopped_by, ""
        self.step_active.emit(-1)
        self.running_changed.emit()
        if self._notify_done:
            self.tray_note.emit(f"Parado: {why}" if why else "O macro terminou.", "AutoClick Pro")
        if not why:   # por condição, o aviso já saiu em _on_condition
            self._event("macro_stopped")

    def _on_condition(self, why: str) -> None:
        self._stopped_by = why or "condição de parada"
        self.toast.emit(f"Macro parado: {self._stopped_by}", "error" if self._stopped_by.startswith("erro") else "info")
        self._event("macro_stopped_by_cond", why)

    def _on_variable(self, name: str, value: object) -> None:
        self.variables[name] = str(value)
        self.variable_changed.emit(name, str(value))

    def toggle_pause(self) -> None:
        if not self.macro_running:
            return
        runner = self.runner.get_sequential_runner()
        runner.resume() if runner.is_paused else runner.pause()
        self.running_changed.emit()

    @property
    def debugging(self) -> bool:
        return self._debug is not None

    def next_step(self) -> None:
        if self._debug:
            self._debug.set()

    def _event(self, name: str, label: str = "") -> None:
        """Avisos do celular ligados a eventos; falha de rede não para o macro."""
        try:
            self.ntfy.fire_event(name, label=label)
        except Exception:
            pass

    # ─────────────────────────────────────────────────────────────
    # Macro: edição
    # ─────────────────────────────────────────────────────────────
    def _remember(self) -> None:
        self._undo.append(copy.deepcopy(self.steps))
        del self._undo[:-self.UNDO_MAX]

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    def undo(self) -> None:
        if self._undo:
            self.steps = self._undo.pop()
            self.steps_changed.emit()

    def add_step(self, step: MacroStep, index: int | None = None) -> None:
        self.add_steps([step], index)

    def add_steps(self, steps: list[MacroStep], index: int | None = None) -> None:
        self._remember()
        place = len(self.steps) if index is None else index
        self.steps[place:place] = steps
        self.steps_changed.emit()

    def replace_step(self, index: int, step: MacroStep) -> None:
        if 0 <= index < len(self.steps):
            self._remember()
            self.steps[index] = step
            self.steps_changed.emit()

    def remove_step(self, index: int) -> None:
        if 0 <= index < len(self.steps):
            self._remember()
            del self.steps[index]
            self.steps_changed.emit()

    def duplicate_step(self, index: int) -> None:
        if 0 <= index < len(self.steps):
            self.add_step(copy.deepcopy(self.steps[index]), index + 1)

    def move_step(self, index: int, target: int) -> bool:
        """Leva o passo para a posição `target`; os outros se ajustam."""
        if index == target or not (0 <= index < len(self.steps) and 0 <= target < len(self.steps)):
            return False
        self._remember()
        self.steps.insert(target, self.steps.pop(index))
        self.steps_changed.emit()
        return True

    def clear_steps(self) -> None:
        if self.steps:
            self._remember()
            self.steps = []
            self.steps_changed.emit()

    # ─────────────────────────────────────────────────────────────
    # Macro: gravação
    # ─────────────────────────────────────────────────────────────
    def toggle_recording(self, clicked_on: Callable[[MacroStep], bool] | None = None) -> None:
        """`clicked_on` diz se um passo foi o clique no próprio botão de parar."""
        if self.recording:
            self.stop_recording(clicked_on)
        elif self.preparing:
            self.preparing = False         # segundo toque cancela a contagem
            self.countdown.emit("", 0)
            self.running_changed.emit()
        else:
            self._prepare_recording()

    def _prepare_recording(self) -> None:
        if not HAS_PYNPUT:
            self.toast.emit("A gravação precisa do pynput. Rode o instalador de novo.", "error")
            return
        if self.macro_running:
            self.stop_macro()
        self.preparing = True
        self.running_changed.emit()
        self.count_down("Gravando em", 3, self._start_recording, lambda: self.preparing)

    def count_down(self, text: str, seconds: int, done: Callable[[], None],
                   keep: Callable[[], bool] = lambda: True) -> None:
        """Contagem visível; `keep` falso cancela."""
        if not keep():
            return
        self.countdown.emit(text, seconds)
        if seconds:
            QTimer.singleShot(1000, lambda: self.count_down(text, seconds - 1, done, keep))
        else:
            done()

    def _start_recording(self) -> None:
        self.preparing = False
        # Uma sigla expandida durante a gravação entraria no macro como teclas soltas
        self._hotstrings_before_rec = bool(self.hotstrings.is_running)
        if self._hotstrings_before_rec:
            self.hotstrings.stop()
        ignore = [getattr(self.prefs, key) for key, _label in HOTKEYS]
        if self.recorder.start(capture_keyboard=self.record_keyboard, ignore_keys=ignore):
            self.recording = True
        else:
            self._resume_hotstrings()
            self.toast.emit("Não foi possível começar a gravação.", "error")
        self.running_changed.emit()

    def _resume_hotstrings(self) -> None:
        if self._hotstrings_before_rec:
            self._hotstrings_before_rec = False
            self.hotstrings.start()

    def stop_recording(self, clicked_on: Callable[[MacroStep], bool] | None = None) -> None:
        steps = self.recorder.stop()
        if steps and clicked_on and clicked_on(steps[-1]):
            steps.pop()
        self.recording = False
        self._resume_hotstrings()
        self.running_changed.emit()
        if not steps:
            self.toast.emit("Nenhuma ação foi gravada.", "warning")
            return
        self._relative_to_window(steps)
        self._remember()
        self.steps.extend(steps)
        self.steps_changed.emit()
        self.toast.emit("1 passo gravado" if len(steps) == 1 else f"{len(steps)} passos gravados", "success")

    def _relative_to_window(self, steps: list[MacroStep]) -> None:
        """Com janela escolhida, guarda a posição dentro dela: funciona mesmo se ela mudar de lugar."""
        rect = self.driver.get_window_rect(self.target_hwnd) if self.target_hwnd else None
        if not rect or rect[2] <= 0 or rect[3] <= 0:
            return
        left, top, width, height = rect
        for step in steps:
            for x, y, rel_x, rel_y in (("x", "y", "rel_x", "rel_y"), ("x2", "y2", "rel_x2", "rel_y2")):
                if getattr(step, x) is not None and getattr(step, y) is not None:
                    setattr(step, rel_x, round((getattr(step, x) - left) / width, 4))
                    setattr(step, rel_y, round((getattr(step, y) - top) / height, 4))

    # ─────────────────────────────────────────────────────────────
    # Parar tudo
    # ─────────────────────────────────────────────────────────────
    @property
    def busy(self) -> bool:
        return self.clicking or self.typing or self.macro_running or self.recording or self.preparing \
            or self.waiting

    def stop_all(self, clicked_on: Callable[[MacroStep], bool] | None = None) -> None:
        """Gravando, só encerra a gravação; senão, para o que estiver rodando."""
        self.cancel_wait()
        if self.recording:
            self.stop_recording(clicked_on)
            return
        if self.preparing:
            self.toggle_recording()
        if self.clicking:
            self.stop_clicking()
        if self.typing:
            self.stop_typing()
        if self.macro_running:
            self.stop_macro()

    # ─────────────────────────────────────────────────────────────
    # Teclas do app
    # ─────────────────────────────────────────────────────────────
    def bind_hotkeys(self) -> None:
        if self._listener is not None:
            return                         # volta a ligar quando a escolha da tecla terminar
        actions = {"hk_clk": self.click_key, "hk_key": self.toggle_typing, "hk_macro": self.toggle_macro,
                   "hk_pause": self.toggle_pause, "hk_rec": self.toggle_recording, "hk_stop": self.stop_all}

        def pressed(name: str) -> None:
            if name == "hk_stop" and not self.recording:
                self.runner.stop_all()     # direto, para parar mesmo com a tela ocupada
            self.post(actions[name])

        def click_released() -> None:
            if self._holding:
                self.runner.get_click_loop().stop()
            self.post(self.click_key_up)

        refused = self.hotkeys.bind((getattr(self.prefs, name), lambda n=name: pressed(n), name == "hk_stop",
                                     click_released if name == "hk_clk" else None)
                                    for name in actions if getattr(self.prefs, name))
        for key in refused:
            self.toast.emit(f"A tecla {key.upper()} não pôde ser usada.", "warning")

    @property
    def listening(self) -> bool:
        return self._listener is not None

    def listen_key(self, done: Callable[[str], None]) -> None:
        """Entrega a próxima tecla ou combinação apertada, até `cancel_listen`."""
        self.cancel_listen()
        self.hotkeys.unbind()              # apertar F6 aqui escolhe a tecla, não começa a clicar
        listener = KeyListener(lambda key: self.post(lambda: self._heard(listener, key, done)))
        self._listener = listener
        self.listening_changed.emit(True)

    def _heard(self, listener: KeyListener, key: str, done: Callable[[str], None]) -> None:
        if self._listener is listener:
            self.cancel_listen()
            done(key)

    def cancel_listen(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            listener.stop()
            self.bind_hotkeys()
            self.listening_changed.emit(False)

    def set_hotkey(self, name: str, key: str) -> None:
        taken = next((text for other, text in HOTKEYS if key and other != name and getattr(self.prefs, other) == key), "")
        if taken:
            self.toast.emit(f"{key.upper()} já é usada para “{taken}”.", "warning")
        else:
            setattr(self.prefs, name, key)
            self.bind_hotkeys()
            if key and "+" not in key and (len(key) == 1 or key in TYPING_KEYS):
                self.toast.emit(f"{key.upper()} também vai disparar quando você estiver digitando. "
                                "F1 a F12 são mais seguras.", "warning")
        self.prefs_changed.emit()

    # ─────────────────────────────────────────────────────────────
    # Atalhos de texto
    # ─────────────────────────────────────────────────────────────
    def set_hotstrings_on(self, on: bool) -> None:
        self.hotstrings.fast_mode = bool(self.prefs.hotstring_fast_mode)
        self.hotstrings.start() if on else self.hotstrings.stop()
        self.prefs.hotstrings_on = on
        self.hotstrings_changed.emit()

    def set_fast_mode(self, on: bool) -> None:
        self.prefs.hotstring_fast_mode = self.hotstrings.fast_mode = on

    def save_hotstrings(self, items: list[dict]) -> None:
        self.hotstrings.set_all(items)
        self._save("os atalhos", lambda: self.hotstrings.save(paths.HOTSTRINGS_PATH))
        self.hotstrings_changed.emit()

    def _on_expand(self, trigger: str) -> None:
        self.toast.emit(f"{trigger} virou texto", "success")
        self._event("hotstring_fired", trigger)

    # ─────────────────────────────────────────────────────────────
    # Agenda
    # ─────────────────────────────────────────────────────────────
    def save_rule(self, rule: ScheduleRule) -> None:
        if not self.scheduler.update(rule.id, rule):
            self.scheduler.add(rule)
        self._saved_schedule()

    def remove_rule(self, rule_id: str) -> None:
        self.scheduler.remove(rule_id)
        self._saved_schedule()

    def toggle_rule(self, rule_id: str) -> None:
        self.scheduler.toggle(rule_id)
        self._saved_schedule()

    def _saved_schedule(self) -> None:
        self._save("a agenda", lambda: self.scheduler.save(paths.SCHEDULER_PATH))
        self.schedule_changed.emit()

    def fire_rule(self, rule: ScheduleRule) -> None:
        """Executa o macro agendado sem mexer no que está aberto."""
        name = rule.name or f"Agenda das {rule.time}"
        self._sync_runner()
        if self.macro_running:
            self.toast.emit(f"“{name}” não rodou: outro macro estava em execução.", "warning")
        else:
            path = self.slot_path(rule.macro_target) if rule.macro_kind == "slot" else rule.macro_target
            try:
                if self.start_macro(load_script(path), name):
                    self.toast.emit(f"“{name}” começou", "success")
            except (OSError, TypeError, ValueError, AttributeError):
                self.toast.emit(f"“{name}” não rodou: o macro não foi encontrado.", "error")
        self._saved_schedule()         # uma regra de uma vez só se desliga sozinha

    # ─────────────────────────────────────────────────────────────
    # Celular
    # ─────────────────────────────────────────────────────────────
    def save_phone(self) -> None:
        self._save("os ajustes do celular", lambda: self.ntfy.save(paths.NTFY_CONFIG_PATH))
        self.phone_changed.emit()

    def _set_phone_status(self, status: str) -> None:
        self.phone_status = status
        self.phone_changed.emit()

    def set_phone_on(self, on: bool) -> None:
        if on:
            if not self.ntfy.has_topic():
                self.new_pairing()
            self.ntfy.start()
        else:
            self.ntfy.stop()
        self.prefs.phone_on = on
        self.phone_changed.emit()

    def new_pairing(self) -> None:
        """Troca o endereço secreto: o celular antigo deixa de receber e de comandar."""
        was_on = bool(self.ntfy.is_running)
        if was_on:
            self.ntfy.stop()
        self.ntfy.set_topic(self.ntfy.generate_topic())
        self.save_phone()
        if was_on:
            self.ntfy.start()

    def test_phone(self) -> None:
        if not self.ntfy.has_topic():
            self.new_pairing()

        def send() -> None:
            ok = self.ntfy.publish("Tudo certo! O AutoClick PRO consegue falar com este celular.",
                                   title="Conexão funcionando", priority=3)
            self.post(lambda: self.toast.emit(*(("Aviso enviado ao celular", "success") if ok else
                                                ("O aviso não saiu. Confira a internet.", "error"))))

        threading.Thread(target=send, daemon=True).start()

    # ─────────────────────────────────────────────────────────────
    # Preferências
    # ─────────────────────────────────────────────────────────────
    def set_multi_roblox(self, on: bool) -> None:
        if multi_roblox.enable() if on else multi_roblox.disable():
            self.prefs.multi_roblox = on
        else:
            self.toast.emit("Isso só funciona no Windows.", "warning")
        self.prefs_changed.emit()

    def set_target(self, hwnd: int, title: str) -> None:
        self.target_hwnd, self.target_title, self.use_target = hwnd, title, bool(hwnd)

    # ─────────────────────────────────────────────────────────────
    # Perfis e sessão
    # ─────────────────────────────────────────────────────────────
    @staticmethod
    def slot_path(slot: int | str) -> str:
        return os.path.join(paths.PROFILES_DIR, f"slot{slot}.json")

    def slot_used(self, slot: int) -> bool:
        return os.path.exists(self.slot_path(slot))

    def slot_label(self, slot: int) -> str:
        return self.slot_names[slot - 1] or f"Perfil {slot}"

    def profile(self) -> dict:
        self.script.macro_steps = [macrostep_to_dict(step) for step in self.steps]
        self.script.stop_conditions = [stop_cond_to_dict(sc) for sc in self.stops]
        return profile_to_dict(self.script, self.prefs)

    def apply_script(self, script: MacroScript) -> None:
        """Abre um perfil no editor."""
        # Lê tudo antes de trocar: um arquivo ruim não pode deixar metade aberta
        steps = [macrostep_from_dict(d) for d in script.macro_steps or [] if isinstance(d, dict)]
        stops = [stop_cond_from_dict(d) for d in script.stop_conditions or [] if isinstance(d, dict)]
        script.seq_positions = [p for p in script.seq_positions or [] if isinstance(p, dict)]
        self.steps, self.stops = steps, stops
        for f in fields(MacroScript):   # arquivos antigos podem trazer números onde esperamos texto
            if f.type == "str" and not isinstance(getattr(script, f.name), str):
                setattr(script, f.name, str(getattr(script, f.name)))
        self.script = script
        self.script_changed.emit()
        self.steps_changed.emit()
        self.stops_changed.emit()

    def apply_prefs(self, prefs: UIProfile) -> None:
        self.prefs = prefs
        self.hotstrings.fast_mode = bool(prefs.hotstring_fast_mode)
        if prefs.multi_roblox:
            prefs.multi_roblox = bool(multi_roblox.enable())
        self.bind_hotkeys()
        self.prefs_changed.emit()

    def save_slot(self, slot: int) -> None:
        data = self.profile() | {"slot_name": self.slot_names[slot - 1]}
        if self._save("o perfil", lambda: write_json(self.slot_path(slot), data)):
            self.toast.emit(f"Salvo em {self.slot_label(slot)}", "success")
            self.prefs_changed.emit()

    def rename_slot(self, slot: int) -> None:
        """Guarda o nome novo no perfil salvo, sem mexer no conteúdo dele."""
        name, path = self.slot_names[slot - 1], self.slot_path(slot)
        data = read_json(path)
        if data is not None and data.get("slot_name", "") != name:
            self._save("o nome do perfil", lambda: write_json(path, data | {"slot_name": name}))
        self.prefs_changed.emit()

    def load_slot(self, slot: int) -> None:
        if not self.slot_used(slot):
            self.toast.emit(f"{self.slot_label(slot)} ainda está vazio.", "warning")
        elif self.load_file(self.slot_path(slot)):
            self.slot_names[slot - 1] = (read_json(self.slot_path(slot)) or {}).get("slot_name", "")
            self.prefs_changed.emit()

    def save_file(self, path: str) -> None:
        if self._save("o arquivo", lambda: write_json(path, self.profile())):
            self.toast.emit(f"Salvo em {os.path.basename(path)}", "success")

    def load_file(self, path: str) -> bool:
        """Abre um perfil. As teclas e o som são do app e não mudam."""
        try:
            before = copy.deepcopy(self.steps)
            self.apply_script(load_script(path))
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            self.toast.emit("Este arquivo não pôde ser aberto. Nada foi alterado.", "error")
            return False
        if before:
            self._undo.append(before)      # Desfazer traz de volta o macro que estava aberto
            self.steps_changed.emit()
        self.toast.emit("Perfil aberto", "success")
        return True

    def _save(self, what: str, write: Callable[[], None]) -> bool:
        try:
            write()
            return True
        except OSError as exc:
            self.toast.emit(f"Não foi possível salvar {what}: {exc.strerror or exc}", "error")
            return False

    def save_session(self) -> None:
        """Guarda o que está na tela, se mudou desde a última vez."""
        data = copy.deepcopy(self.profile())
        if data != self._last_session and self._save("a sessão", lambda: write_json(paths.SESSION_PATH, data)):
            self._last_session = data

    def _restore_session(self) -> None:
        slots = []
        for slot in (1, 2, 3):
            data = read_json(self.slot_path(slot))
            if data is not None:
                self.slot_names[slot - 1] = str(data.get("slot_name", ""))
                slots.append((os.path.getmtime(self.slot_path(slot)), data))
        if not os.path.exists(paths.SESSION_PATH):
            # Versões antigas guardavam as teclas só nos perfis: usa as do mais recente
            if slots:
                self.apply_prefs(ui_from_dict(max(slots, key=lambda s: s[0])[1]))
            return
        try:
            with open(paths.SESSION_PATH, encoding="utf-8") as f:
                data = json.load(f)
            script, prefs = script_from_dict(data), ui_from_dict(data)
            self.apply_script(script)
            self.apply_prefs(prefs)
        except Exception:
            # Guarda o arquivo ruim em vez de gravar por cima dele
            set_aside(paths.SESSION_PATH)
            QTimer.singleShot(600, lambda: self.toast.emit(
                "A sessão anterior não pôde ser lida. Guardei uma cópia dela.", "warning"))

    # ─────────────────────────────────────────────────────────────
    # Exemplos prontos
    # ─────────────────────────────────────────────────────────────
    def apply_template(self, template) -> int | None:
        """Aplica um exemplo de ui/templates.py. Devolve a tela a abrir, ou None se não aplicou."""
        config = dict(template.config)
        if template.type == "hotstring":
            items = self.hotstrings.get_all()
            if any(item.get("trigger") == config["trigger"] for item in items):
                self.toast.emit(f"Você já tem um atalho {config['trigger']}.", "warning")
                return None
            self.save_hotstrings([*items, config])
            return 3
        if template.type == "macro":
            config["macro_rep_mode"] = config.pop("rep_mode", "infinite")
            config["macro_rep_count"] = config.pop("rep_count", "1")
            self._remember()
            self.script.macro_steps = config.pop("macro_steps", [])
            self.script.stop_conditions = config.pop("stop_conditions", [])
            for name, value in config.items():
                setattr(self.script, name, value)
            self.apply_script(self.script)
            return 2
        names = {"var_mouse_btn": "mouse_button"}
        for name, value in config.items():
            name = names.get(name, name.removeprefix("var_"))
            if name in MacroScript.__dataclass_fields__:
                setattr(self.script, name, value)
            elif hasattr(self, name):      # simultaneous
                setattr(self, name, value)
        self.script_changed.emit()
        return 0 if template.type == "autoclick" else 1

    # ─────────────────────────────────────────────────────────────
    # Atualizar
    # ─────────────────────────────────────────────────────────────
    def look_for_updates(self, asked: bool = False) -> None:
        """Procura uma versão nova sem travar a tela. `asked`: a pessoa pediu, então sempre responde."""
        if self.update_progress is not None or not (asked or self.prefs.check_updates):
            return

        def look() -> None:
            updates.clean()
            try:
                found = updates.latest()
            except DownloadError as exc:
                if asked:
                    self.post(lambda why=str(exc): self.toast.emit(why, "error"))
                return
            self.post(lambda: self._found_release(found, asked))

        threading.Thread(target=look, daemon=True).start()

    def _found_release(self, found: updates.Release | None, asked: bool) -> None:
        if found is None:
            if asked:
                self.toast.emit(f"Você já tem a versão mais nova, a {VERSION}.", "success")
            return
        self.release = found
        self.update_changed.emit()
        if asked:
            self.toast.emit(f"Saiu a versão {found.version}. Clique em Atualizar, no menu ao lado.", "success")
        elif self.prefs.update_told != found.version:
            self.tray_note.emit("Abra o app e clique em Atualizar.", f"Saiu a versão {found.version} do AutoClick Pro")
        self.prefs.update_told = found.version

    def install_update(self) -> None:
        """Baixa o instalador, abre e pede para o app fechar. O instalador reabre o app."""
        release = self.release
        if release is None or self.update_progress is not None:
            return
        self._set_update_progress(0)

        def work() -> None:
            try:
                setup = updates.download(
                    release, lambda percent: self._post_latest("atualização", self._set_update_progress, percent))
                updates.install(setup)
            except DownloadError as exc:
                self.post(lambda why=str(exc): self._update_failed(why))
            else:
                self.post(self.update_started.emit)

        threading.Thread(target=work, daemon=True).start()

    def _set_update_progress(self, percent: int | None) -> None:
        self.update_progress = percent
        self.update_changed.emit()

    def _update_failed(self, why: str) -> None:
        self._set_update_progress(None)
        self.toast.emit(why, "error")

    # ─────────────────────────────────────────────────────────────
    # Leitura de tela: opcional, baixada só por quem quer
    # ─────────────────────────────────────────────────────────────
    def reader_ready(self) -> bool:
        return self.driver.has_opencv() and self.driver.has_tesseract()

    def download_reader(self) -> None:
        if self.reader_progress is not None:
            return
        self._set_reader(0)

        def work() -> None:
            why = ""
            try:
                screen_reader.download(lambda percent: self._post_latest("leitura", self._set_reader, percent))
            except DownloadError as exc:
                why = str(exc)
            self.post(lambda: self._reader_done(why))

        threading.Thread(target=work, daemon=True).start()

    def _set_reader(self, percent: int | None, why: str = "") -> None:
        self.reader_progress, self.reader_error = percent, why
        self.reader_changed.emit()

    def _reader_done(self, why: str) -> None:
        self._set_reader(None, why)
        self.toast.emit(why or "Leitura de tela instalada.", "error" if why else "success")

    # ─────────────────────────────────────────────────────────────
    # Desinstalar
    # ─────────────────────────────────────────────────────────────
    def uninstall(self) -> bool:
        """Abre o desinstalador, que espera o app fechar. False se o app não foi instalado."""
        if paths.INSTALLED:
            program = os.path.join(paths.APP_DIR, "unins000.exe")
            if not os.path.exists(program):
                return False
            subprocess.Popen([program])
            return True
        folder = os.path.join(os.environ.get("LOCALAPPDATA", ""), "AutoClickPro")
        script = os.path.join(folder, "desinstalar.bat")
        if not os.path.exists(script):
            return False
        appdata, home = os.environ.get("APPDATA", ""), os.environ.get("USERPROFILE", "")
        pinned = os.path.join(appdata, "Microsoft", "Internet Explorer", "Quick Launch")
        for place in (os.path.join(home, "Desktop"), os.path.join(home, "OneDrive", "Desktop"),
                      os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
                      os.path.join(pinned, "User Pinned", "TaskBar"), pinned):
            try:
                os.remove(os.path.join(place, "AutoClick Pro.lnk"))
            except OSError:
                pass   # não existe ou está em uso: o .bat tenta de novo
        subprocess.Popen(f'start "AutoClick Pro - Desinstalador" cmd /c "timeout /t 2 /nobreak >nul && "{script}""',
                         shell=True, cwd=folder)
        return True
