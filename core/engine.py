"""
core/engine.py — Lógica de automação sem UI.

Classes:
  ClickLoop   — loop de cliques em thread separada
  TypeLoop    — loop de digitação em thread separada
  MacroRunner — coordenador; base para macros sequenciais futuros

Sem imports de tkinter. Comunicação com a UI é feita exclusivamente via callbacks.
"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from typing import Callable

import pyautogui

from core.driver import WindowsDriver

# Mapa de tokens especiais no texto de digitação → nomes de teclas do pyautogui
_KEY_TOKEN_MAP: dict[str, str] = {
    "{ENTER}": "enter",       "{TAB}": "tab",         "{UP}": "up",
    "{DOWN}": "down",         "{LEFT}": "left",        "{RIGHT}": "right",
    "{BACKSPACE}": "backspace", "{DELETE}": "delete",
    "{ESCAPE}": "escape",     "{HOME}": "home",        "{END}": "end",
    "{PGUP}": "pageup",       "{PGDN}": "pagedown",    "{SPACE}": "space",
    "{F1}": "f1",   "{F2}": "f2",   "{F3}": "f3",   "{F4}": "f4",
    "{F5}": "f5",   "{F6}": "f6",   "{F7}": "f7",   "{F8}": "f8",
    "{F9}": "f9",   "{F10}": "f10", "{F11}": "f11", "{F12}": "f12",
}


def _parse_type_tokens(text: str) -> list[tuple[str, str]]:
    """Converte texto com tokens especiais em lista de (kind, value).

    kind='char'  → caractere a digitar via pyautogui.write
    kind='key'   → tecla especial a pressionar via pyautogui.press
    """
    tokens: list[tuple[str, str]] = []
    i = 0
    while i < len(text):
        if text[i] == "{":
            end = text.find("}", i)
            if end != -1:
                token = text[i:end + 1].upper()
                if token in _KEY_TOKEN_MAP:
                    tokens.append(("key", _KEY_TOKEN_MAP[token]))
                    i = end + 1
                    continue
        tokens.append(("char", text[i]))
        i += 1
    return tokens


def _to_number(text: str) -> int | float | None:
    """Converte só quando o número representa o texto sem perda.

    "00123" (CEP, código) e números com mais dígitos do que um float guarda
    continuam texto: virariam 123 e um valor diferente do original.
    """
    text = text.strip()
    for kind in (int, float):
        try:
            value = kind(text)
        except ValueError:
            continue
        if str(value) == text and text[-1].isdigit():   # exclui "nan" e "inf"
            return value
    return None


def _number_from_ocr(text: str) -> int | float:
    """Primeiro número de um texto lido da tela; 0 se não houver nenhum.

    Aceita separador de milhar ("1,234" e "1.234.567") e vírgula decimal ("12,5").
    """
    match = re.search(r"-?\d+(?:[.,]\d+)*", text)
    if not match:
        return 0
    raw = match.group(0)
    if re.fullmatch(r"-?[1-9]\d{0,2}(,\d{3})+(\.\d+)?", raw):
        raw = raw.replace(",", "")
    elif re.fullmatch(r"-?[1-9]\d{0,2}(\.\d{3})+(,\d+)?", raw):
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", ".")
        whole, _, rest = raw.partition(".")
        raw = f"{whole}.{rest.split('.')[0]}" if rest else whole
    value = float(raw)
    return int(value) if value.is_integer() else value


_NO_TESSERACT = "O macro não consegue ler textos da tela. Baixe a leitura de tela em Ajustes."
_WINDOW_CLOSED = "A janela escolhida foi fechada."


class _WorkerLoop:
    """Base dos loops em thread: cada start() cria uma execução independente.

    O sinal de cancelamento pertence à execução, não ao objeto. Assim, parar e
    iniciar rápido não "ressuscita" a thread anterior que ainda estava dormindo.
    """

    _SLEEP_SLICE_S = 0.05   # atraso máximo para reagir ao Stop durante esperas

    def __init__(self, driver: WindowsDriver) -> None:
        self._driver = driver
        self._thread: threading.Thread | None = None
        self._cancel: threading.Event | None = None   # execução atual
        self._local = threading.local()               # execução desta thread

    def _launch(self, target: Callable[..., None], *args) -> None:
        self._halt()
        cancel = threading.Event()
        self._cancel = cancel

        def _worker() -> None:
            self._local.cancel = cancel
            target(*args)

        self._thread = threading.Thread(target=_worker, daemon=True)
        self._thread.start()

    def _halt(self) -> None:
        """Cancela a execução atual, vista de fora da thread do loop."""
        cancel, self._cancel = self._cancel, None
        if cancel is not None:
            cancel.set()

    @property
    def _running(self) -> bool:
        """Dentro do loop: esta execução segue ativa? Fora: há execução ativa?"""
        cancel = getattr(self._local, "cancel", None) or self._cancel
        return cancel is not None and not cancel.is_set()

    @property
    def is_running(self) -> bool:
        return self._running

    def _end_run(self) -> None:
        """Encerra a execução a partir da própria thread do loop."""
        self._local.cancel.set()

    def _notify_stop(self, on_stop: Callable[[], None] | None) -> None:
        """Avisa a UI, a menos que ela mesma tenha parado ou já haja outra execução."""
        if on_stop and self._cancel is self._local.cancel:
            on_stop()

    def _failsafe_hit(self) -> bool:
        """Parada de emergência: mouse no canto superior esquerdo (0, 0)."""
        try:
            x, y = self._driver.get_position()
            return x == 0 and y == 0
        except Exception:
            return False

    def _on_failsafe(self) -> None:
        self._end_run()

    def _check_failsafe(self) -> None:
        if self._running and self._failsafe_hit():
            self._on_failsafe()

    def _sleep(self, seconds: float) -> None:
        """time.sleep que acorda no Stop ou na parada de emergência.

        Usa time.sleep em fatias (e não Event.wait) porque a espera de Event no
        Windows tem resolução de ~15ms, o que limitaria o modo Turbo.
        Também por isso usa perf_counter: até o Python 3.12, o monotonic do
        Windows só avança de ~15 em 15ms.
        """
        deadline = time.perf_counter() + seconds
        while self._running:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                return
            time.sleep(min(self._SLEEP_SLICE_S, remaining))
            self._check_failsafe()


class ClickLoop(_WorkerLoop):
    """Loop de automação de cliques em daemon thread (sem tkinter).

    Uso:
        loop = ClickLoop(driver)
        loop.configure(interval_ms=100, ..., on_click=callback)
        loop.start()
        loop.stop()
    """

    def __init__(self, driver: WindowsDriver) -> None:
        super().__init__(driver)
        self._cfg: dict = {}
        # Disparos da execução atual. A UI pode ler este contador quando quiser,
        # em vez de receber um evento por clique (pesado no modo Turbo).
        self.clicks = 0

        # Callbacks fornecidos pela UI — chamados a partir da thread do loop
        self.on_click: Callable[[], None] | None = None
        self.on_overlay_update: Callable[[int | None, int | None], None] | None = None
        self.on_stop: Callable[[], None] | None = None
        self.on_play_sound: Callable[[], None] | None = None
        self.on_warning: Callable[[str], None] | None = None

    def configure(
        self, *,
        interval_ms: int,
        button: str,
        double: bool,
        burst: int,
        pos_mode: str,
        pos_x: int,
        pos_y: int,
        seq_positions: list,
        simultaneous: bool = False,
        target_hwnd: int = 0,
        humanize: bool,
        humanize_pct: float,
        jitter: bool,
        jitter_px: int,
        rep_mode: str,
        rep_count: int,
        sound_enabled: bool,
        on_click: Callable[[], None] | None = None,
        on_overlay_update: Callable[[int | None, int | None], None] | None = None,
        on_stop: Callable[[], None] | None = None,
        on_play_sound: Callable[[], None] | None = None,
        on_warning: Callable[[str], None] | None = None,
    ) -> None:
        """Configura parâmetros do loop. Chame antes de start()."""
        self._cfg = {
            "interval_ms":  interval_ms,
            "button":       button,
            "double":       double,
            "burst":        burst,
            "pos_mode":     pos_mode,
            "pos_x":        pos_x,
            "pos_y":        pos_y,
            "seq_positions": list(seq_positions),
            "simultaneous": simultaneous,
            "target_hwnd":  target_hwnd,
            "humanize":     humanize,
            "humanize_pct": humanize_pct,
            "jitter":       jitter,
            "jitter_px":    jitter_px,
            "rep_mode":     rep_mode,
            "rep_count":    rep_count,
            "sound_enabled": sound_enabled,
        }
        self.on_click         = on_click
        self.on_overlay_update = on_overlay_update
        self.on_stop          = on_stop
        self.on_play_sound    = on_play_sound
        self.on_warning       = on_warning

    def start(self) -> None:
        """Inicia o loop em daemon thread."""
        self.clicks = 0
        self._launch(self._loop, self._cfg, self.on_stop)

    def stop(self) -> None:
        """Sinaliza o loop para parar na próxima iteração."""
        self._halt()

    def _loop(self, cfg: dict, on_stop: Callable[[], None] | None) -> None:
        try:
            self._run_clicks(cfg)
        finally:
            self._notify_stop(on_stop)

    def _run_clicks(self, cfg: dict) -> None:
        seq_index = 0
        limit: int | None = None
        if cfg["rep_mode"] == "count":
            limit = max(1, cfg["rep_count"])
        count = 0
        next_at = time.perf_counter()

        while self._running:
            if limit is not None and count >= limit:
                break

            # Failsafe: mover mouse para (0, 0) interrompe o loop
            self._check_failsafe()
            if not self._running:
                break

            # Intervalo com humanização (variação aleatória de ±pct%)
            base_ms: int = cfg["interval_ms"]
            if cfg["humanize"]:
                pct = cfg["humanize_pct"] / 100
                delta = base_ms * pct
                actual_ms = max(0.0, random.uniform(base_ms - delta, base_ms + delta))
            else:
                actual_ms = float(base_ms)

            # Determinar posição do clique
            cx: int | None = None
            cy: int | None = None
            extra_ms = 0.0

            # Modo simultâneo: envia PostMessage para TODOS os pontos sem mover o mouse
            if (cfg["simultaneous"]
                    and cfg["pos_mode"] == "sequence"
                    and cfg["seq_positions"]):
                for pos in cfg["seq_positions"]:
                    self._driver.perform_click_virtual(
                        pos["x"], pos["y"],
                        button=cfg["button"],
                        double=cfg["double"],
                        burst=cfg["burst"],
                    )
            else:
                if cfg["pos_mode"] == "sequence" and cfg["seq_positions"]:
                    pos = cfg["seq_positions"][seq_index % len(cfg["seq_positions"])]
                    cx, cy = pos["x"], pos["y"]
                    extra_ms = float(pos.get("delay_ms", 0))
                    seq_index += 1
                elif cfg["pos_mode"] == "fixed":
                    cx = cfg["pos_x"]
                    cy = cfg["pos_y"]
                    if cfg["jitter"]:
                        px = cfg["jitter_px"]
                        cx += random.randint(-px, px)
                        cy += random.randint(-px, px)

                # Modo "posição atual do cursor": cx fica None — NÃO movemos o cursor
                # (SendInput com só down/up usa a posição atual automaticamente).
                # Movê-lo causaria drift acumulado: pixel→0-65535→pixel tem erro de
                # arredondamento por divisão inteira, deslocando o cursor 1-2px por clique.
                is_cursor_mode = (cx is None)

                # Pegar posição real só pra overlay/target_hwnd, sem usar pra mover
                if is_cursor_mode:
                    try:
                        cx, cy = self._driver.get_position()
                    except Exception:
                        pass

                # Notificar UI para mover overlay (thread-safe via self.after no callback)
                if self.on_overlay_update and cx is not None:
                    self.on_overlay_update(cx, cy)

                # Executar clique — janela específica usa PostMessage; senão SendInput direto
                hwnd = cfg["target_hwnd"]
                if hwnd and self._driver.window_exists(hwnd) is False:
                    if self.on_warning:
                        self.on_warning(_WINDOW_CLOSED)
                    break
                if hwnd and cx is not None:
                    self._driver.perform_click_to_hwnd(
                        hwnd, cx, cy,
                        button=cfg["button"],
                        double=cfg["double"],
                        burst=cfg["burst"],
                    )
                else:
                    # Em modo cursor, passa None pra não mover (evita drift)
                    self._driver.perform_click(
                        None if is_cursor_mode else cx,
                        None if is_cursor_mode else cy,
                        button=cfg["button"],
                        double=cfg["double"],
                        burst=cfg["burst"],
                    )

            self.clicks += 1
            if self.on_click:
                self.on_click()

            if cfg["sound_enabled"] and actual_ms >= 50:
                if self.on_play_sound:
                    self.on_play_sound()

            count += 1
            # Conta a partir do horário previsto, para o tempo gasto no próprio clique
            # não se somar ao intervalo. Atrasado, descansa ao menos meio intervalo:
            # nunca dispara em rajada para compensar.
            interval_s = (actual_ms + extra_ms) / 1000
            now = time.perf_counter()
            next_at = max(next_at + interval_s, now + interval_s / 2)
            self._sleep(next_at - now)


class TypeLoop(_WorkerLoop):
    """Loop de digitação automática em daemon thread (sem tkinter).

    Uso:
        loop = TypeLoop(driver)
        loop.configure(text="Olá {ENTER}", interval_ms=50, ...)
        loop.start()
        loop.stop()
    """

    def __init__(self, driver: WindowsDriver) -> None:
        super().__init__(driver)
        self._cfg: dict = {}

        # Callbacks fornecidos pela UI
        self.on_status: Callable[[str], None] | None = None
        self.on_stop: Callable[[], None] | None = None

    def configure(
        self, *,
        text: str,
        interval_ms: int,
        interval_max_ms: int = 0,
        rep_mode: str,
        rep_count: int,
        delay_s: float,
        paste_mode: bool = False,
        press_enter: bool = False,
        on_status: Callable[[str], None] | None = None,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        """Configura parâmetros do loop. Chame antes de start()."""
        self._cfg = {
            "text":            text,
            "interval_ms":     interval_ms,
            "interval_max_ms": interval_max_ms if interval_max_ms > interval_ms else interval_ms,
            "rep_mode":        rep_mode,
            "rep_count":       rep_count,
            "delay_s":         delay_s,
            "paste_mode":      paste_mode,
            "press_enter":     press_enter,
        }
        self.on_status = on_status
        self.on_stop   = on_stop

    def start(self) -> None:
        """Inicia o loop em daemon thread."""
        self._launch(self._loop, self._cfg, self.on_stop)

    def stop(self) -> None:
        """Sinaliza o loop para parar na próxima iteração."""
        self._halt()

    def _loop(self, cfg: dict, on_stop: Callable[[], None] | None) -> None:
        # O modo colar usa a área de transferência: devolve o que havia nela
        saved = self._driver.save_clipboard() if cfg["paste_mode"] else None
        try:
            self._run_typing(cfg)
        finally:
            if saved:
                time.sleep(0.15)   # o app ainda pode estar lendo a última colagem
                self._driver.restore_clipboard(saved)
            self._notify_stop(on_stop)

    def _run_typing(self, cfg: dict) -> None:
        delay = cfg["delay_s"]

        if self.on_status:
            self.on_status(f"⏳  Iniciando em {delay:.0f}s...")
        self._sleep(delay)

        if not self._running:
            return

        tokens = _parse_type_tokens(cfg["text"])
        interval_min_s = cfg["interval_ms"] / 1000
        interval_max_s = cfg["interval_max_ms"] / 1000
        paste_mode     = cfg.get("paste_mode", False)

        def _rand_interval() -> float:
            return random.uniform(interval_min_s, interval_max_s)

        max_reps: int | None = None
        if cfg["rep_mode"] == "count":
            max_reps = max(1, cfg["rep_count"])

        count = 0
        last_status = -1.0

        while self._running:
            if max_reps is not None and count >= max_reps:
                break
            self._check_failsafe()
            if not self._running:
                break
            # No máximo 10 avisos por segundo: mais que isso só atrasa a interface
            now = time.monotonic()
            if self.on_status and now - last_status >= 0.1:
                last_status = now
                if max_reps is not None:
                    self.on_status(f"⌨  Repetição {count + 1}/{max_reps}")
                else:
                    self.on_status(f"⌨  Repetição {count + 1}")
            try:
                if paste_mode:
                    self._run_paste(tokens, _rand_interval)
                else:
                    for kind, value in tokens:
                        if not self._running:
                            break
                        self._driver.perform_type(kind, value)
                        self._sleep(_rand_interval())
                if self._running and cfg.get("press_enter"):
                    self._driver.perform_type("key", "enter")
                if paste_mode:
                    # Não há caracteres para espaçar: o intervalo separa as colagens
                    self._sleep(_rand_interval())
                self._sleep(0.001)   # com intervalo 0, deixa os outros programas respirarem
            except pyautogui.FailSafeException:
                break
            except Exception as exc:
                if self.on_status:
                    self.on_status(f"Erro: {exc}")
                break
            count += 1

    def _run_paste(self, tokens: list[tuple[str, str]], get_interval: Callable[[], float]) -> None:
        """Agrupa runs de chars consecutivos e cola via Ctrl+V; tokens 'key' viram tecla."""
        buf: list[str] = []
        for kind, value in tokens:
            if not self._running:
                break
            if kind == "char":
                buf.append(value)
            else:
                # Flush buffer pendente antes de pressionar tecla especial
                if buf:
                    self._paste_chunk("".join(buf))
                    buf.clear()
                self._driver.perform_type("key", value)
                self._sleep(get_interval())
        if buf and self._running:
            self._paste_chunk("".join(buf))

    def _paste_chunk(self, text: str) -> None:
        """Coloca texto no clipboard e dispara Ctrl+V."""
        if not text:
            return
        if not self._driver.set_clipboard_text(text):
            # Fallback: digita caractere por caractere
            for ch in text:
                if not self._running:
                    return
                self._driver.perform_type("char", ch)
            return
        # Delays alinhados com paste_text (driver.py). 80ms pre e 80ms pos
        # cobrem Discord/WhatsApp/Roblox em loops longos sem cortar.
        self._sleep(0.08)
        if not self._running:
            return
        self._driver.perform_type("key", "ctrl+v")   # scan code: aceito por jogos
        self._sleep(0.08)


class _StepError(Exception):
    """Falha em uma ação do macro, já com a mensagem que o usuário vai ler."""


class MacroContext:
    """Estado mutável compartilhado durante a execução de um macro.

    Permite que steps comuniquem entre si: variáveis nomeadas, última imagem
    encontrada (pra offsets/clicks relativos), texto OCR mais recente, fila de
    matches (pra find-all). Persiste durante todo o `_run()` — resetado em cada
    chamada a `start()`.
    """

    def __init__(self) -> None:
        # Carrega variaveis persistentes ($-prefixadas) do disco.
        # Variaveis novas setadas durante a run sao salvas em _notify_var.
        try:
            from core.persistent_vars import load_all as _load_persistent
            self.variables: dict[str, str | int | float] = _load_persistent()
        except Exception:
            self.variables = {}
        self.last_match: tuple[int, int, int, int] | None = None  # (x,y,w,h)
        self.last_ocr_text: str = ""
        self.matches_queue: list = []
        # Pilha de branch para if/else/endif — cada item: "exec" | "skip" | "skip_nested"
        # Vazia = fluxo normal. Vê _execute_step / docstring no plano.
        self.branch_stack: list[str] = []
        # call_macro: caminhos absolutos dos macros em execução (detecta ciclo)
        self.call_stack: set[str] = set()
        # Teclas e botões segurados por key_down/mouse_down, para soltar no Stop
        self.held_keys: set[str] = set()
        self.held_buttons: set[str] = set()
        # Condições de parada: valem em sub-macros e durante as esperas
        self.stop_conditions: list = []
        self.on_stop_condition: Callable[[str], None] | None = None
        self.last_image_check = 0.0
        # Avisos já dados nesta execução: cada um sai uma vez só
        self.on_warning: Callable[[str], None] | None = None
        self.warned: set[str] = set()
        # Variáveis "$" que ainda não foram para o disco
        self.unsaved: dict[str, object] = {}
        self.last_save = float("-inf")


class SequentialRunner(_WorkerLoop):
    """Executa uma lista de MacroSteps em sequência em daemon thread."""

    # Cap pra evitar crescimento ilimitado se um macro chama muitos sub-macros
    # diferentes ao longo do tempo. 32 cobre cenários reais com folga.
    _MACRO_CACHE_MAX = 32

    def __init__(self, driver: WindowsDriver) -> None:
        super().__init__(driver)
        self._step_event: threading.Event | None = None
        self._on_variable_change: Callable[[str, object], None] | None = None
        # Pausa cooperativa — checada entre steps
        self._paused = False
        self._pause_cond = threading.Condition()
        # Cache de sub-macros (call_macro): path → (mtime, steps).
        # Evita re-ler+parsear JSON a cada chamada num loop. Invalida quando
        # o arquivo é modificado em disco (compara mtime). Capped a _MACRO_CACHE_MAX.
        self._macro_cache: dict[str, tuple[float, list]] = {}

    def start(
        self,
        steps: list,
        repeat_count: int | None,
        loop_delay_ms: int,
        on_step: Callable[[int], None] | None,
        on_stop: Callable[[], None] | None,
        target_hwnd: int = 0,
        speed: float = 1.0,
        step_event: threading.Event | None = None,
        on_variable_change: Callable[[str, object], None] | None = None,
        stop_conditions: list | None = None,
        on_stop_condition: Callable[[str], None] | None = None,
        on_warning: Callable[[str], None] | None = None,
        start_delay_s: float = 0.0,
    ) -> None:
        # Reset estado de pausa: se uma execução anterior foi interrompida
        # com _paused=True (ex: app fechado durante pause), sem isso a nova
        # execução entraria em wait infinito no primeiro check de pause.
        self._paused = False
        self._step_event = step_event
        self._on_variable_change = on_variable_change
        self._launch(self._run, steps, repeat_count, loop_delay_ms, on_step, on_stop,
                     target_hwnd, speed, step_event,
                     stop_conditions or [], on_stop_condition, on_warning, start_delay_s)

    def stop(self) -> None:
        self._halt()
        self.resume()  # garante que sai do wait se estava pausado
        if self._step_event is not None:
            self._step_event.set()  # desbloqueia se pausado em debug mode

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        with self._pause_cond:
            self._paused = False
            self._pause_cond.notify_all()

    def _on_failsafe(self) -> None:
        self._end_run()
        report = getattr(self._local, "on_stop_condition", None)
        if report and self._cancel is self._local.cancel:
            report("parada de emergência (mouse no canto da tela)")

    @property
    def is_paused(self) -> bool:
        return self._paused

    def _run(
        self,
        steps: list,
        repeat_count: int | None,
        loop_delay_ms: int,
        on_step: Callable[[int], None] | None,
        on_stop: Callable[[], None] | None,
        target_hwnd: int = 0,
        speed: float = 1.0,
        step_event: threading.Event | None = None,
        stop_conditions: list | None = None,
        on_stop_condition: Callable[[str], None] | None = None,
        on_warning: Callable[[str], None] | None = None,
        start_delay_s: float = 0.0,
    ) -> None:
        loops = 0
        spd = max(0.1, speed)
        ctx = MacroContext()
        ctx.stop_conditions = stop_conditions or []
        ctx.on_stop_condition = on_stop_condition
        ctx.on_warning = on_warning
        self._local.ctx = ctx
        self._local.on_stop_condition = on_stop_condition
        # Mínimo de 1ms entre loops — sem isso, macros muito rápidos em jogos
        # (Roblox em particular) saturam o input queue e travam a janela.
        # Defesa em profundidade: a UI também aplica esse mínimo no spinbox.
        effective_loop_delay = max(1, loop_delay_ms)
        try:
            self._sleep(start_delay_s)
            while self._running:
                if repeat_count is not None and loops >= repeat_count:
                    break
                # Reset branch stack a cada iteração: garante consistência se o macro
                # tem if mal-balanceado, não deixa estado vazar entre loops
                ctx.branch_stack = []
                self._run_steps(steps, ctx, target_hwnd, spd,
                                step_event=step_event, on_step=on_step)
                if self._running:
                    self._wait(effective_loop_delay / spd / 1000, ctx)
                loops += 1
        except Exception as exc:
            # Sem isto o macro sumiria sem explicação para o usuário
            self._end_run()
            if on_stop_condition and self._cancel is self._local.cancel:
                on_stop_condition(str(exc) or type(exc).__name__)
        finally:
            # Tecla ou botão que o macro segurou não pode ficar preso no Windows
            self._release_held(ctx)
            self._save_variables(ctx, now=True)
            self._end_run()
            self._notify_stop(on_stop)

    def _release_held(self, ctx: MacroContext) -> None:
        for key in ctx.held_keys:
            try:
                self._driver.perform_key_up(key)
            except Exception:
                pass
        for button in ctx.held_buttons:
            try:
                self._driver.perform_mouse_up(button=button)
            except Exception:
                pass

    def _press_held(self, ctx: MacroContext) -> None:
        """Volta a segurar, depois da pausa, o que _release_held soltou."""
        for key in ctx.held_keys:
            self._driver.perform_key_down(key)
        for button in ctx.held_buttons:
            self._driver.perform_mouse_down(button=button)

    def _warn(self, ctx: MacroContext, text: str) -> None:
        """Conta ao usuário o que falhou sem parar o macro, uma vez por execução."""
        if text not in ctx.warned:
            ctx.warned.add(text)
            if ctx.on_warning:
                ctx.on_warning(text)

    def _warn_if_missing(self, ctx: MacroContext, installed: Callable[[], bool], text: str) -> None:
        """Avisa se falta um programa. Confere uma vez por execução, porque é lento."""
        if text not in ctx.warned and installed() is False:
            self._warn(ctx, text)
        ctx.warned.add(text)

    def _run_steps(
        self,
        steps: list,
        ctx: MacroContext,
        target_hwnd: int,
        spd: float,
        step_event: threading.Event | None = None,
        on_step: Callable[[int], None] | None = None,
    ) -> None:
        """Executa uma lista de steps. Reutilizável por call_macro (recursivo)."""
        i = 0
        while i < len(steps) and self._running:
            # Pausa e stop conditions são checadas ANTES de cada step
            self._hold_while_paused()
            self._check_failsafe()
            self._apply_stop_conditions(ctx)
            self._save_variables(ctx)
            if not self._running:
                break

            step = steps[i]
            is_skipping = any(s in ("skip", "skip_nested") for s in ctx.branch_stack)
            if on_step and not is_skipping:
                on_step(i)
            # Para wait, delay_ms É o tempo de espera; para os demais é pré-delay
            if step.action == "wait":
                # wait também respeita branch (não dorme se está pulando)
                if not is_skipping:
                    # Se max>0 e min<=max, sorteia delay aleatorio entre eles
                    # (min pode ser 0 — "entre 0 e 100ms" e padrao util)
                    wait_ms = step.delay_ms
                    if (step.delay_ms_max and step.delay_ms_max > 0
                            and step.delay_ms_max >= max(0, step.delay_ms_min or 0)):
                        wait_ms = random.randint(max(0, step.delay_ms_min or 0),
                                                  step.delay_ms_max)
                    self._wait(wait_ms / spd / 1000, ctx)
                skip = 0
            else:
                # Pré-delay só se NÃO estamos pulando (se/else/endif sempre processam)
                if step.delay_ms > 0 and not is_skipping and step.action not in ("if", "else", "endif"):
                    self._wait(step.delay_ms / spd / 1000, ctx)
                if not self._running:
                    break
                try:
                    skip = self._execute_step(step, ctx, target_hwnd, spd)
                except _StepError:
                    raise   # veio de um macro chamado, já com a mensagem pronta
                except pyautogui.FailSafeException:
                    self._on_failsafe()
                    break
                except Exception as exc:
                    raise _StepError(f"erro na ação {i + 1} ({step.action}): {exc}") from exc
            # Step-by-step debug: aguarda sinal da UI para avançar
            if step_event is not None and self._running:
                while not step_event.wait(0.1) and self._running:
                    self._check_failsafe()
                step_event.clear()
                if not self._running:
                    break
            self._jump(steps[i + 1:i + 1 + skip], ctx)
            i += 1 + skip

    @staticmethod
    def _jump(skipped: list, ctx: MacroContext) -> None:
        """Mantém a conta dos blocos "se" ao pular passos.

        Pular um "senão" ou "fim do se" sem isto deixaria os dois lados rodarem.
        """
        opened = 0   # blocos que começam dentro do trecho pulado
        for step in skipped:
            if step.action == "if":
                opened += 1
                ctx.branch_stack.append("exec")
            elif step.action == "else" and not opened and ctx.branch_stack:
                ctx.branch_stack[-1] = "skip"
            elif step.action == "endif" and ctx.branch_stack:
                opened = max(0, opened - 1)
                ctx.branch_stack.pop()

    def _hold_while_paused(self) -> float:
        """Espera enquanto o macro estiver pausado. Retorna os segundos parados."""
        if not self._paused:
            return 0.0
        begin = time.monotonic()
        # Uma tecla presa atrapalharia quem pausou justamente para usar o computador
        ctx = getattr(self._local, "ctx", None)
        if ctx:
            self._release_held(ctx)
        with self._pause_cond:
            while self._paused and self._running:
                self._pause_cond.wait(timeout=0.1)
        if ctx and self._running:
            self._press_held(ctx)
        return time.monotonic() - begin

    def _wait(self, seconds: float, ctx: MacroContext) -> None:
        """Espera respeitando Stop, pausa e condições de parada.

        O tempo pausado não conta: uma espera de 60s continua de onde parou.
        """
        deadline = time.monotonic() + seconds
        while self._running:
            deadline += self._hold_while_paused()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self._sleep(min(0.1, remaining))
            self._save_variables(ctx)
            if remaining > 0.1:
                self._apply_stop_conditions(ctx)

    def _apply_stop_conditions(self, ctx: MacroContext, images: bool = True) -> None:
        """Encerra o macro se alguma condição de parada disparou.

        images=False deixa de fora as de imagem, que são lentas.
        """
        if not ctx.stop_conditions or not self._running:
            return
        triggered = self._check_stop_conditions(ctx.stop_conditions, ctx, images)
        if triggered is None:
            return
        if ctx.on_stop_condition and self._cancel is self._local.cancel:
            try:
                ctx.on_stop_condition(triggered)
            except Exception:
                pass
        self._end_run()

    def _poll(self, ctx: MacroContext, timeout_ms: int, check: Callable[[], object],
              every: float, images: bool = True):
        """Repete check() até dar um valor verdadeiro. None se o tempo acabar ou o macro parar.

        Respeita a pausa, sem contar o tempo pausado, e as condições de parada.
        O prazo é em tempo real, mesmo com o macro acelerado: o jogo ou o site do
        outro lado não fica mais rápido.
        """
        deadline = time.monotonic() + max(0, timeout_ms) / 1000
        while self._running:
            deadline += self._hold_while_paused()
            self._apply_stop_conditions(ctx, images)
            if not self._running:
                return None
            result = check()
            if self._paused:
                continue   # pausado durante a busca: confere de novo ao voltar
            if result:
                return result if self._running else None
            if time.monotonic() >= deadline:
                return None
            self._sleep(every)
        return None

    def _find_image(self, step, ctx: MacroContext) -> tuple[int, int, int, int] | None:
        found = self._driver.find_image_on_screen(step.image_data, threshold=step.image_threshold or 0.9)
        if found:
            ctx.last_match = found
        else:
            self._warn_if_missing(ctx, self._driver.has_opencv,
                                  "O macro não consegue achar imagens. Baixe a leitura de tela em Ajustes.")
        return found

    def _point(self, step, target_hwnd: int, second: bool = False) -> tuple[int | None, int | None]:
        """Ponto do passo na tela. Com janela-alvo, acompanha a posição dela."""
        x, y, rel_x, rel_y = ((step.x2, step.y2, step.rel_x2, step.rel_y2) if second else
                              (step.x, step.y, step.rel_x, step.rel_y))
        if target_hwnd and rel_x is not None and rel_y is not None:
            rect = self._driver.get_window_rect(target_hwnd)
            if rect:
                left, top, w, h = rect
                return int(left + rel_x * w), int(top + rel_y * h)
        return x, y

    def _resolve_var_value(self, value: str, ctx: MacroContext, keep_keys: bool = False,
                           escape: Callable[[str], str] = str) -> str:
        """Substitui {nome} e {$nome} pelos valores das variáveis.

        keep_keys: preserva {ENTER}, {TAB} e outras teclas que não sejam variáveis.
        escape: aplicado a cada valor antes de entrar no texto.
        """
        if not value or "{" not in value:
            return value
        def repl(m: "re.Match") -> str:
            if keep_keys and m.group(1) not in ctx.variables and m.group(0).upper() in _KEY_TOKEN_MAP:
                return m.group(0)
            return escape(str(ctx.variables.get(m.group(1), "")))
        return re.sub(r"\{(\$?\w+)\}", repl, value)

    def _save_variables(self, ctx: MacroContext, now: bool = False) -> None:
        """Grava as variáveis "$" no máximo uma vez por segundo, e ao terminar.

        Um contador em um macro rápido gravaria o arquivo centenas de vezes por segundo.
        """
        if not ctx.unsaved or not now and time.monotonic() - ctx.last_save < 1.0:
            return
        from core.persistent_vars import save_many
        if save_many(ctx.unsaved):
            ctx.unsaved = {}
        ctx.last_save = time.monotonic()

    def _notify_var(self, name: str, value: object) -> None:
        # Persiste em disco se a var e $-prefixada (convencao de persistencia)
        if name and name.startswith("$"):
            ctx = self._local.ctx
            ctx.unsaved[name] = value
            self._save_variables(ctx)
        if self._on_variable_change:
            try:
                self._on_variable_change(name, value)
            except Exception:
                pass

    def _pixel_matches(self, x: int, y: int, rgb: list, tolerance: int) -> bool:
        """True se a cor do pixel bate. Ponto fora da tela nunca bate."""
        try:
            color = self._driver.get_pixel_color(x, y)
        except OSError:
            return False
        return all(abs(c - t) <= tolerance for c, t in zip(color, rgb))

    def _click_via_target(self, x: int | None, y: int | None, button: str, double: bool,
                          target_hwnd: int) -> None:
        """Dispara clique respeitando janela-alvo: PostMessage se setada, senão SendInput."""
        if target_hwnd:
            if self._driver.window_exists(target_hwnd) is False:
                self._warn(self._local.ctx, _WINDOW_CLOSED)
            if x is None or y is None:      # clique "onde o cursor estiver"
                x, y = self._driver.get_position()
            self._driver.perform_click_to_hwnd(
                target_hwnd, x, y, button=button, double=double)
        else:
            self._driver.perform_click(x, y, button=button, double=double)

    def _click_box(self, box: tuple[int, int, int, int], times: int, target_hwnd: int) -> None:
        """Clica no centro de uma área encontrada na tela."""
        left, top, w, h = box
        for _ in range(times):
            if self._running:
                self._click_via_target(left + w // 2, top + h // 2, "left", False, target_hwnd)

    def _compare(self, left, right, op: str) -> bool:
        """Compara dois valores. Tenta numérico, fallback pra string."""
        try:
            ln, rn = float(left), float(right)
            if op == "==": return ln == rn
            if op == "!=": return ln != rn
            if op == "<":  return ln < rn
            if op == ">":  return ln > rn
            if op == "<=": return ln <= rn
            if op == ">=": return ln >= rn
        except (ValueError, TypeError):
            pass
        ls, rs = str(left), str(right)
        if op == "==":          return ls == rs
        if op == "!=":          return ls != rs
        if op == "contains":    return rs in ls
        if op == "starts_with": return ls.startswith(rs)
        if op == "<":           return ls < rs
        if op == ">":           return ls > rs
        if op == "<=":          return ls <= rs
        if op == ">=":          return ls >= rs
        return False

    def _eval_condition(self, step, ctx: MacroContext, target_hwnd: int) -> bool:
        """Avalia uma condição (cond_type=var/image/pixel). Retorna True/False."""
        cond_type = step.cond_type or "var"
        if cond_type == "var":
            left = ctx.variables.get(step.var_name, "")
            right = self._resolve_var_value(step.cond_value, ctx)
            return self._compare(left, right, step.cond_op or "==")
        if cond_type == "image":
            # `if image present` é snapshot — queremos saber se a imagem está
            # AGORA na tela, não esperar até `image_timeout_ms` ela aparecer.
            # Pra esperar, o usuário usa wait_image antes do if.
            found = self._find_image(step, ctx)
            present = found is not None
            return present if (step.cond_op or "present") == "present" else (not present)
        if cond_type == "pixel":
            x, y = self._point(step, target_hwnd)
            if step.color_rgb and len(step.color_rgb) == 3 and x is not None and y is not None:
                matched = self._pixel_matches(x, y, step.color_rgb,
                                              step.color_tolerance)
                return matched if (step.cond_op or "match") == "match" else (not matched)
        return False

    def _check_stop_conditions(self, stop_conditions: list, ctx: MacroContext,
                               images: bool = True) -> str | None:
        """Itera stop conditions. Retorna label da primeira que disparar, ou None.

        Stop conditions de IMAGEM são caras (locateOnScreen + OpenCV) — checadas
        no máximo a cada 250ms para não estrangular macros longos. Pixel/var são
        baratas e checadas a cada step.
        """
        now = time.monotonic()
        # Throttle só nas conditions de imagem; primeira chamada sempre roda.
        do_image = images and (now - ctx.last_image_check) >= 0.25
        for sc in stop_conditions:
            if not getattr(sc, "enabled", True):
                continue
            try:
                t = getattr(sc, "type", "image")
                if t == "image" and sc.image_data:
                    if not do_image:
                        continue
                    if self._driver.find_image_on_screen(sc.image_data, sc.image_threshold):
                        return sc.label or "image detectada"
                elif t == "pixel" and sc.color_rgb and sc.x is not None and sc.y is not None:
                    if self._pixel_matches(sc.x, sc.y, sc.color_rgb, sc.color_tolerance):
                        return sc.label or "pixel match"
                elif t == "var" and sc.var_name:
                    left = ctx.variables.get(sc.var_name, "")
                    right = self._resolve_var_value(sc.var_value, ctx)
                    if self._compare(left, right, sc.var_op or "=="):
                        return sc.label or f"{sc.var_name} {sc.var_op} {sc.var_value}"
            except Exception:
                pass
        if do_image:
            ctx.last_image_check = now
        return None

    def _execute_step(self, step, ctx: MacroContext, target_hwnd: int = 0,
                       spd: float = 1.0) -> int:
        """Executa um único MacroStep via WindowsDriver. Retorna quantos steps pular."""
        action = step.action
        n = max(1, step.repeat)

        # ── Controle de fluxo if/else/endif: SEMPRE processado, mesmo em skip ──
        if action == "if":
            is_skipping = any(s in ("skip", "skip_nested") for s in ctx.branch_stack)
            if is_skipping:
                ctx.branch_stack.append("skip_nested")
            else:
                result = self._eval_condition(step, ctx, target_hwnd)
                ctx.branch_stack.append("exec" if result else "skip")
            return 0
        if action == "else":
            if ctx.branch_stack and ctx.branch_stack[-1] != "skip_nested":
                ctx.branch_stack[-1] = "skip" if ctx.branch_stack[-1] == "exec" else "exec"
            return 0
        if action == "endif":
            if ctx.branch_stack:
                ctx.branch_stack.pop()
            return 0

        # ── Steps normais: pulados se estamos em branch falso ────────────────
        if any(s in ("skip", "skip_nested") for s in ctx.branch_stack):
            return 0

        # Resolver coordenadas relativas → absolutas quando janela-alvo disponível
        x, y = self._point(step, target_hwnd)

        if action in ("click", "double_click", "right_click"):
            double = (action == "double_click")
            btn = "right" if action == "right_click" else step.button
            for _ in range(n):
                if not self._running:
                    break
                self._click_via_target(x, y, btn, double, target_hwnd)
        elif action == "move":
            if x is not None and y is not None:
                self._driver.perform_move(x, y)
        elif action == "mouse_down":
            ctx.held_buttons.add(step.button or "left")
            self._driver.perform_mouse_down(x=x, y=y, button=step.button or "left")
        elif action == "mouse_up":
            self._driver.perform_mouse_up(button=step.button or "left")
            ctx.held_buttons.discard(step.button or "left")
        elif action == "key_down":
            if step.key:
                ctx.held_keys.add(step.key)
                self._driver.perform_key_down(step.key)
        elif action == "key_up":
            if step.key:
                self._driver.perform_key_up(step.key)
                ctx.held_keys.discard(step.key)
        elif action == "type":
            if step.text:
                resolved = self._resolve_var_value(step.text, ctx, keep_keys=True)
                tokens = _parse_type_tokens(resolved)
                # Texto longo PURO (sem tokens especiais) → paste mode:
                # instantâneo, evita auto-format de WhatsApp/Discord engasgar.
                only_chars = all(k == "char" for k, _ in tokens)
                if only_chars and len(resolved) > 20:
                    if self._driver.paste_text(resolved):
                        return 0
                    # Clipboard falhou — cai pra digitação tradicional
                for kind, value in tokens:
                    if not self._running:
                        break
                    self._driver.perform_type(kind, value)
        elif action == "scroll":
            for _ in range(n):
                if not self._running:
                    break
                self._driver.perform_scroll(
                    x, y, dy=step.scroll_dy,
                    smooth=getattr(step, "scroll_smooth", False),
                    keep_going=lambda: self._running,
                )
        elif action == "drag":
            x2, y2 = self._point(step, target_hwnd, second=True)
            if None not in (x, y, x2, y2):
                self._driver.perform_drag(
                    x, y, x2, y2,
                    duration_ms=max(50, int(step.drag_duration_ms / spd)),
                    button=step.button,
                    keep_going=lambda: self._running,
                )
        elif action == "wait_image":
            if step.image_data:
                want_present = (step.image_wait_for or "present") == "present"
                # 200ms = ~5 buscas por segundo: suficiente e leve para a CPU
                self._poll(ctx, step.image_timeout_ms or 5000,
                           lambda: (self._find_image(step, ctx) is not None) == want_present, 0.2)
        elif action == "wait_pixel":
            # Polling rápido de UM pixel via GDI (~0.1ms/chamada). A 200Hz
            # (5ms entre samples) a janela de reação é <10ms — suficiente
            # pra skill checks de Roblox (janela típica 50-150ms). Por isso as
            # condições de parada por imagem ficam de fora durante esta espera.
            if (step.color_rgb and len(step.color_rgb) == 3
                    and x is not None and y is not None):
                want_match = (step.image_wait_for or "present") == "present"
                matched = self._poll(
                    ctx, step.image_timeout_ms or 5000,
                    lambda: self._pixel_matches(x, y, step.color_rgb, step.color_tolerance) == want_match,
                    0.005, images=False)
                if not matched:
                    # Timeout sem match — pula N steps (igual image_click)
                    return step.image_skip_steps
        elif action == "call_macro":
            target = self._resolve_macro_target(step.call_target_kind, step.call_target)
            if target is None:
                name = (f"o perfil {step.call_target}" if step.call_target_kind == "slot"
                        else os.path.basename(step.call_target or "") or "o arquivo")
                self._warn(ctx, f"O macro chamado não foi encontrado: {name}.")
                return 0
            if target in ctx.call_stack:
                self._warn(ctx, "Um macro chama a si mesmo. Essa chamada foi pulada.")
                return 0
            ctx.call_stack.add(target)
            # Isola branch_stack: sub-macro tem seu próprio espaço de if/else,
            # se ele tem if mal-balanceado não contamina o macro chamador.
            saved_branch = ctx.branch_stack
            ctx.branch_stack = []
            try:
                sub_steps = self._load_macro_steps(target)
                if not sub_steps:
                    self._warn(ctx, f"O macro chamado não tem passos: {os.path.basename(target)}.")
                # Reutiliza o mesmo ctx: variáveis compartilhadas entre macros
                self._run_steps(sub_steps, ctx, target_hwnd, spd)
            finally:
                ctx.branch_stack = saved_branch
                ctx.call_stack.discard(target)
        elif action == "key_press":
            if step.key:
                for _ in range(n):
                    if not self._running:
                        break
                    self._driver.perform_type("key", step.key)
        elif action == "pixel_check":
            if step.color_rgb and len(step.color_rgb) == 3 and x is not None and y is not None:
                matched = self._pixel_matches(x, y, step.color_rgb, step.color_tolerance)
                should_skip = (
                    (step.color_condition == "match"    and matched) or
                    (step.color_condition == "no_match" and not matched)
                )
                return step.skip_steps if should_skip else 0
        elif action == "image_click":
            if step.image_data:
                found_box = self._poll(ctx, step.image_timeout_ms,
                                       lambda: self._find_image(step, ctx), 0.1)
                if not self._running:
                    return 0
                if not found_box:
                    return step.image_skip_steps
                self._click_box(found_box, n, target_hwnd)
        elif action == "click_text":
            if step.text_to_find:
                region = None
                if step.text_use_region and step.ocr_w > 0 and step.ocr_h > 0 \
                        and x is not None and y is not None:
                    region = (x, y, step.ocr_w, step.ocr_h)
                found_box = self._driver.find_text_on_screen(
                    text=step.text_to_find,
                    region=region,
                    match_mode=step.text_match_mode or "contains",
                    case_sensitive=step.text_case_sensitive,
                    lang=step.ocr_lang or "eng",
                )
                if not found_box:
                    self._warn_if_missing(ctx, self._driver.has_tesseract, _NO_TESSERACT)
                    return step.text_skip_steps
                ctx.last_match = found_box
                self._click_box(found_box, n, target_hwnd)
        elif action == "ocr_read":
            if step.ocr_w > 0 and step.ocr_h > 0 and x is not None and y is not None and step.ocr_var:
                img = self._driver.capture_region(x, y, step.ocr_w, step.ocr_h)
                text = self._driver.run_ocr(img, step.ocr_lang or "eng", step.ocr_whitelist)
                if not text:
                    self._warn_if_missing(ctx, self._driver.has_tesseract, _NO_TESSERACT)
                ctx.last_ocr_text = text
                if step.ocr_to_number:
                    ctx.variables[step.ocr_var] = _number_from_ocr(text)
                else:
                    ctx.variables[step.ocr_var] = text
                self._notify_var(step.ocr_var, ctx.variables[step.ocr_var])
        elif action == "clipboard_set":
            # Coloca texto no clipboard. Aceita {var} pra interpolar variáveis.
            resolved = self._resolve_var_value(step.var_value or "", ctx)
            self._driver.set_clipboard_text(str(resolved))
        elif action == "clipboard_get":
            # Lê o clipboard e salva em ctx.variables[var_name]. Sem var_name = no-op.
            if step.var_name:
                text = self._driver.get_clipboard_text() or ""
                ctx.variables[step.var_name] = text
                self._notify_var(step.var_name, text)
        elif action == "wait_window":
            if step.window_title:
                from core.windows import list_visible_windows
                wanted = step.window_title.lower()

                def is_open() -> bool:
                    try:
                        return any(wanted in title.lower() for _, title in list_visible_windows())
                    except Exception:
                        return False

                self._poll(ctx, step.window_timeout_ms or 5000, is_open, 0.3)
        elif action == "http_request":
            self._do_http_request(step, ctx)
        elif action == "fishing_pd_track":
            self._do_fishing_pd_track(step, ctx, x, y)
        elif action == "open_target":
            self._do_open_target(step, ctx)
        elif action == "note":
            pass  # comentario decorativo; nao executa nada
        elif action == "set_var":
            if step.var_name:
                resolved = self._resolve_var_value(step.var_value, ctx)
                op = step.var_op or "set"
                if op == "set":
                    number = _to_number(resolved)
                    ctx.variables[step.var_name] = resolved if number is None else number
                elif op == "concat":
                    current = ctx.variables.get(step.var_name, "")
                    ctx.variables[step.var_name] = f"{current}{resolved}"
                elif op == "from_clipboard":
                    ctx.variables[step.var_name] = self._driver.get_clipboard_text()
                elif op == "to_clipboard":
                    self._driver.set_clipboard_text(str(resolved))
                else:
                    current = ctx.variables.get(step.var_name, 0)
                    try:
                        cur_n = float(current)
                        val_n = float(resolved)
                        if op == "add":   result = cur_n + val_n
                        elif op == "sub": result = cur_n - val_n
                        elif op == "mul": result = cur_n * val_n
                        elif op == "div":
                            result = cur_n / val_n if val_n != 0 else cur_n
                        else: result = cur_n
                        ctx.variables[step.var_name] = int(result) if float(result).is_integer() else result
                    except (ValueError, TypeError):
                        pass  # operação aritmética em string não-numérica → ignora
                self._notify_var(step.var_name, ctx.variables.get(step.var_name))
        return 0

    # ── Helper para http_request ─────────────────────────────────────────────
    def _do_http_request(self, step, ctx: MacroContext) -> None:
        """Executa step http_request: HTTP via requests, salva resposta em var.

        Interpola {var} em URL/body/headers/auth_value. Erros de rede são
        silenciosos no macro (pra não derrubar loop); usuário pode opcionalmente
        checar http_save_status_var (-1 quando timeout/conexão falha).
        """
        if not step.http_url:
            return
        try:
            import requests
        except ImportError:
            return  # requests deveria estar presente (vem com ntfy), mas defensivo
        url = self._resolve_var_value(step.http_url, ctx)
        body = self._http_body(step.http_body, ctx) if step.http_body else None
        # Parse headers "Key: Value" linha por linha
        headers: dict[str, str] = {}
        for line in (step.http_headers or "").splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                headers[k.strip()] = self._resolve_var_value(v.strip(), ctx)
        # Content-Type default se tem body e usuário não definiu
        if body and not any(h.lower() == "content-type" for h in headers):
            headers["Content-Type"] = "application/json"
        # Auth
        auth = None
        if step.http_auth_kind == "bearer" and step.http_auth_value:
            tok = self._resolve_var_value(step.http_auth_value, ctx)
            headers["Authorization"] = f"Bearer {tok}"
        elif step.http_auth_kind == "basic" and step.http_auth_value:
            creds = self._resolve_var_value(step.http_auth_value, ctx)
            if ":" in creds:
                user, _, pwd = creds.partition(":")
                auth = (user, pwd)
        # Request
        try:
            r = requests.request(
                (step.http_method or "POST").upper(),
                url,
                data=body.encode("utf-8") if body else None,
                headers=headers,
                auth=auth,
                timeout=max(1, step.http_timeout_s or 10),
            )
            if step.var_name:
                ctx.variables[step.var_name] = r.text
                self._notify_var(step.var_name, r.text)
            if step.http_save_status_var:
                ctx.variables[step.http_save_status_var] = r.status_code
                self._notify_var(step.http_save_status_var, r.status_code)
        except Exception:
            # Timeout/conexão/etc: status -1 sinaliza falha se usuário quer saber
            if step.http_save_status_var:
                ctx.variables[step.http_save_status_var] = -1
                self._notify_var(step.http_save_status_var, -1)
            else:
                self._warn(ctx, "Um site chamado pelo macro não respondeu. Confira o endereço e a internet.")

    def _http_body(self, template: str, ctx: MacroContext) -> str:
        """Conteúdo com as variáveis no lugar.

        Aspas ou quebras de linha dentro de uma variável estragariam o JSON:
        se isso acontecer, usa a versão com esses caracteres escapados.
        """
        plain = self._resolve_var_value(template, ctx)
        escaped = self._resolve_var_value(
            template, ctx, escape=lambda v: json.dumps(v, ensure_ascii=False)[1:-1])
        for body in (plain, escaped):
            try:
                json.loads(body)
                return body
            except ValueError:
                continue
        return plain

    # ── Helper para open_target ──────────────────────────────────────────────
    def _do_open_target(self, step, ctx: MacroContext) -> None:
        """Abre/foca um Alvo salvo (app, browser URL, ou janela existente).

        Carrega o TargetManager singleton via core.targets, busca por id,
        chama launch_target() (que ja foca se janela existe) e aguarda
        a janela aparecer ate target_wait_s segundos.

        Se o destino nao existe mais ou nao abre, avisa e segue pro proximo step.
        """
        if not step.target_id:
            return
        try:
            from core.targets import (TargetManager, TARGETS_PATH,
                                       launch_target, wait_for_target_window)
        except ImportError:
            return
        mgr = TargetManager()
        mgr.load(TARGETS_PATH)
        target = mgr.get_by_id(step.target_id)
        if not target:
            self._warn(ctx, "O destino de “Abrir app, site ou janela” não existe mais.")
            return
        if not launch_target(target):
            self._warn(ctx, f"Não foi possível abrir “{target.name}”.")
            return
        wait_s = max(1, int(step.target_wait_s or 8))
        wait_for_target_window(target, timeout_s=float(wait_s),
                               keep_waiting=lambda: self._running)

    # ── Helper para fishing_pd_track ─────────────────────────────────────────
    def _do_fishing_pd_track(self, step, ctx: MacroContext, x: int | None, y: int | None) -> None:
        """Pesca com PD control: rastreia marcador móvel e segura/solta o mouse.

        Captura uma região da tela em loop, encontra o marcador do jogador
        (fish_player_color, ex: branco) e o alvo móvel (fish_target_color, ex:
        cinza escuro) na coluna central onde a cor guia (color_rgb, ex: azul)
        aparece. Aplica PD control com damping adaptativo pra decidir hold ou
        release do mouse, mantendo o player sobre o target.

        Sai quando a cor guia desaparece (= minigame acabou) ou no timeout.
        Solta o mouse no exit, mesmo em caso de exception.

        Algoritmo baseado em macros públicos de pesca de GPO e similares —
        funciona em jogos com minigame "mantenha o marcador alinhado com a barra
        que se move".
        """
        if (x is None or y is None
                or step.ocr_w <= 0 or step.ocr_h <= 0):
            return
        if not step.color_rgb or len(step.color_rgb) != 3:
            return
        if not step.fish_player_color or len(step.fish_player_color) != 3:
            return
        if not step.fish_target_color or len(step.fish_target_color) != 3:
            return

        try:
            import numpy as np
        except ImportError:
            return
        # mss e ~6x mais rapido que PIL.ImageGrab. Fallback pro PIL se ausente.
        try:
            import mss  # type: ignore
            _mss_inst = mss.mss()
            _use_mss = True
        except ImportError:
            _mss_inst = None
            _use_mss = False

        region = (int(x), int(y), step.ocr_w, step.ocr_h)
        mss_region = {"left": region[0], "top": region[1],
                      "width": step.ocr_w, "height": step.ocr_h}
        guide  = np.array(step.color_rgb,        dtype=int)
        player = np.array(step.fish_player_color, dtype=int)
        target = np.array(step.fish_target_color, dtype=int)
        # `or default` quebra com 0 legítimo (color_tolerance=0 = exact match,
        # kp=0 = desliga P, kd=0 = desliga D). Usar None-check explícito.
        tol = max(0, int(step.color_tolerance if step.color_tolerance is not None else 5))
        kp  = float(step.fish_kp if step.fish_kp is not None else 0.3)
        kd  = float(step.fish_kd if step.fish_kd is not None else 0.15)
        pd_clamp         = max(0.01, float(step.fish_pd_clamp if step.fish_pd_clamp is not None else 1.0))
        min_pixels       = max(1, int(step.fish_min_pixels if step.fish_min_pixels is not None else 3))
        wall_ratio       = max(0.0, min(0.5, float(step.fish_wall_ratio if step.fish_wall_ratio is not None else 0.0)))
        fps              = max(0, int(step.fish_fps if step.fish_fps is not None else 30))
        frame_interval   = (1.0 / fps) if fps > 0 else 0.0
        damping_approach = 3.0
        damping_chase    = 0.5
        resend_interval  = 0.2  # s — resend mouseDown/Up pra prevenir desync no Roblox

        button  = step.button or "left"
        timeout = max(1, (step.image_timeout_ms or 60000)) / 1000.0
        deadline = time.monotonic() + timeout

        is_holding      = False
        last_error      = None
        last_target_y   = None
        last_scan_time  = time.monotonic()
        last_resend     = time.monotonic()

        def _color_mask(arr, color):
            """Retorna mask onde arr (..., 3) está dentro de tol de color."""
            return (
                (np.abs(arr[..., 0].astype(int) - color[0]) <= tol) &
                (np.abs(arr[..., 1].astype(int) - color[1]) <= tol) &
                (np.abs(arr[..., 2].astype(int) - color[2]) <= tol)
            )

        try:
            while self._running and time.monotonic() < deadline:
                if self._paused:
                    # Solta mouse durante pause pra não travar o jogo
                    if is_holding:
                        self._driver.perform_mouse_up(button=button)
                        is_holding = False
                    deadline += self._hold_while_paused()
                    if not self._running:
                        break
                    last_scan_time = time.monotonic()
                    continue
                self._apply_stop_conditions(ctx, images=False)
                if not self._running:
                    break

                # 1. Captura região (mss=BGRA, PIL=RGB; sempre acessamos [...,:3] em RGB)
                try:
                    if _use_mss:
                        shot = _mss_inst.grab(mss_region)
                        # mss retorna BGRA; converte BGR -> RGB nas 3 primeiras chans
                        img = np.array(shot, dtype=np.uint8)[..., :3][..., ::-1]
                    else:
                        img = np.array(self._driver.grab_screen(region))
                except Exception:
                    self._sleep(0.05)
                    continue

                # 2. Cor guia → coluna central do medidor
                guide_mask = _color_mask(img, guide)
                if not np.any(guide_mask):
                    break  # guia sumiu = minigame acabou
                _, xs = np.where(guide_mask)
                middle_x = int(np.mean(xs))

                # 3. Slice vertical
                col = img[:, middle_x, :]

                # 4. Player (white) — exige min_pixels contiguos pra filtrar ruido
                pmask = _color_mask(col, player)
                if not np.any(pmask):
                    self._sleep(0.01)
                    continue
                pys = np.where(pmask)[0]
                if len(pys) < min_pixels:
                    self._sleep(0.01)
                    continue
                player_y = int(np.mean(pys))

                # 5. Target (dark) — pega o maior grupo contíguo (>=min_pixels)
                tmask = _color_mask(col, target)
                if not np.any(tmask):
                    self._sleep(0.01)
                    continue
                tys = np.where(tmask)[0]
                gap_tol = max(5, int((pys[-1] - pys[0] + 1) * 2))
                groups, current = [], [int(tys[0])]
                for i in range(1, len(tys)):
                    if tys[i] - tys[i-1] <= gap_tol:
                        current.append(int(tys[i]))
                    else:
                        groups.append(current)
                        current = [int(tys[i])]
                groups.append(current)
                biggest = max(groups, key=len)
                if len(biggest) < min_pixels:
                    self._sleep(0.01)
                    continue
                target_y = (biggest[0] + biggest[-1]) // 2

                # 6. PD control
                error  = player_y - target_y
                p_term = kp * error
                d_term = 0.0
                now = time.monotonic()
                dt  = now - last_scan_time

                if (last_error is not None and last_target_y is not None
                        and dt > 0.001):
                    velocity = (target_y - last_target_y) / dt
                    error_decreasing = abs(error) < abs(last_error)
                    approaching = ((velocity > 0 and error > 0)
                                    or (velocity < 0 and error < 0))
                    damping = damping_approach if (error_decreasing and approaching) \
                                else damping_chase
                    d_term = -kd * damping * velocity

                control = p_term + d_term

                # Wall-clamping: se player perto da borda da regiao, forca max
                # pra empurrar contra a parede (evita perder peixe nos extremos)
                if wall_ratio > 0.0:
                    region_h = img.shape[0]
                    edge_top    = region_h * wall_ratio
                    edge_bottom = region_h * (1.0 - wall_ratio)
                    if player_y < edge_top:
                        control = -pd_clamp     # forca hold (segura mouse)
                    elif player_y > edge_bottom:
                        control = pd_clamp      # forca release

                control = max(-pd_clamp, min(pd_clamp, control))
                should_hold = control <= 0

                # 7. Aplica hold/release com resend periódico
                if should_hold and not is_holding:
                    self._driver.perform_mouse_down(button=button)
                    is_holding  = True
                    last_resend = now
                elif not should_hold and is_holding:
                    self._driver.perform_mouse_up(button=button)
                    is_holding  = False
                    last_resend = now
                elif now - last_resend >= resend_interval:
                    if is_holding:
                        self._driver.perform_mouse_down(button=button)
                    else:
                        self._driver.perform_mouse_up(button=button)
                    last_resend = now

                last_error     = error
                last_target_y  = target_y
                last_scan_time = now

                # FPS cap: dorme o restante do frame pra nao saturar CPU
                if frame_interval > 0:
                    elapsed = time.monotonic() - now
                    sleep_t = frame_interval - elapsed
                    if sleep_t > 0:
                        self._sleep(sleep_t)
        finally:
            # Sempre solta mouse ao sair (sucesso, timeout, ou exception)
            if is_holding:
                try:
                    self._driver.perform_mouse_up(button=button)
                except Exception:
                    pass
            # Libera handles do mss (evita leak de GDI no Windows)
            if _mss_inst is not None:
                try:
                    _mss_inst.close()
                except Exception:
                    pass

    # ── Helpers para call_macro ──────────────────────────────────────────────
    def _resolve_macro_target(self, kind: str, target: str) -> str | None:
        """Converte (kind, target) em caminho absoluto. Retorna None se inválido."""
        from core.paths import PROFILES_DIR
        if kind == "slot":
            try:
                slot = int(target)
                path = os.path.join(PROFILES_DIR, f"slot{slot}.json")
                return path if os.path.exists(path) else None
            except ValueError:
                return None
        return target if target and os.path.exists(target) else None

    def _load_macro_steps(self, path: str) -> list:
        """Carrega e deserializa MacroSteps de um arquivo .json de perfil.

        Usa cache por (path, mtime) — chamadas seguidas no mesmo arquivo
        retornam direto sem tocar disco. Invalidação automática se o arquivo
        muda em disco entre chamadas (mtime difere).
        """
        from core.macro_schema import script_from_dict, macrostep_from_dict
        try:
            mtime = os.path.getmtime(path)
            cached = self._macro_cache.get(path)
            if cached and cached[0] == mtime:
                return cached[1]
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            script = script_from_dict(data)
            steps = [macrostep_from_dict(d) for d in script.macro_steps]
            # Evict mais antigo se atingir o cap (FIFO, suficiente pra esse caso)
            if len(self._macro_cache) >= self._MACRO_CACHE_MAX:
                oldest = next(iter(self._macro_cache))
                self._macro_cache.pop(oldest, None)
            self._macro_cache[path] = (mtime, steps)
            return steps
        except (OSError, KeyError, TypeError, ValueError):
            # ValueError já cobre json.JSONDecodeError (subclasse)
            return []


class MacroRunner:
    """Coordenador de ClickLoop, TypeLoop e SequentialRunner."""

    def __init__(self, driver: WindowsDriver) -> None:
        self._driver     = driver
        self._click_loop = ClickLoop(driver)
        self._type_loop  = TypeLoop(driver)
        self._seq_runner = SequentialRunner(driver)

    def get_click_loop(self) -> ClickLoop:
        return self._click_loop

    def get_type_loop(self) -> TypeLoop:
        return self._type_loop

    def get_sequential_runner(self) -> SequentialRunner:
        return self._seq_runner

    def stop_all(self) -> None:
        """Para todos os loops imediatamente (sinalização)."""
        self._click_loop.stop()
        self._type_loop.stop()
        self._seq_runner.stop()
