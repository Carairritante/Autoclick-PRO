"""Tela Clicar: velocidade, lugar, duração e o cartão ao vivo."""
from __future__ import annotations

import math
import time
from collections import deque

from PySide6.QtCore import Qt, QTimer

from studio.controller import number
from studio.widgets import (Btn, Card, Collapse, Hero, NumField, Page, Segmented, Slider, SwitchLine, box, clear, col,
                            label, row)

SPEEDS = [("1000", "Lento"), ("100", "Normal"), ("50", "Rápido"), ("1", "Turbo"), ("other", "Outra")]
SPEED_NOTES = {"1000": "1 clique por segundo", "100": "10 cliques por segundo", "50": "20 cliques por segundo",
               "1": "O máximo que o computador aguentar"}
SLIDER_MAX = 1000                        # posições do controle, em escala logarítmica
LOG_SLOWEST = math.log(60_000)           # 1 clique por minuto


def pace(ms: int) -> str:
    """Intervalo em palavras: "20 cliques por segundo" ou "1 clique a cada 2,5 s"."""
    if ms <= 500:
        rate = f"{1000 / ms:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        return f"{rate} cliques por segundo"
    if ms < 60_000:
        return f"1 clique a cada {ms / 1000:g} s".replace(".", ",")
    return f"1 clique a cada {ms / 60_000:.4g} min".replace(".", ",")


class ClickPage(Page):
    def __init__(self, window) -> None:
        super().__init__("Clicar sozinho", "Escolha a velocidade e aperte Começar.")
        self.window_, self.app = window, window.app
        self._custom = False
        self._samples: deque[tuple[float, int]] = deque()   # (instante, total) do último segundo
        self.stack.addLayout(row(
            box(col(self._speed_card(), self._place_card(), self._until_card(), self._more_card(), 1, spacing=14)),
            self._live_card(), spacing=18))
        columns = self.stack.itemAt(1).layout()
        columns.setStretch(0, 115)
        columns.setStretch(1, 100)
        columns.setAlignment(self.live, Qt.AlignmentFlag.AlignTop)
        self.stack.addStretch(1)
        self._clock = QTimer(self, interval=100)
        self._clock.timeout.connect(self._show_counters)
        self.app.script_changed.connect(self._script_changed)
        self.app.running_changed.connect(self._show_state)
        self.app.prefs_changed.connect(self._show_state)
        self._script_changed()

    # ── montagem ───────────────────────────────────────────────
    def _speed_card(self) -> Card:
        self.speed = Segmented(SPEEDS, name="Velocidade")
        self.speed.changed.connect(self._pick_speed)
        self.speed_note = label("", "small")
        self.slider = Slider(0, SLIDER_MAX, 0, "Velocidade")
        self.slider.valueChanged.connect(self._slide)
        self.times = {}
        fields = []
        for name, unit, high in (("interval_h", "h", 999), ("interval_m", "min", 9999),
                                 ("interval_s", "s", 99_999), ("interval_ms", "ms", 999_999)):
            field = NumField("0", 0, high, unit, width=62, name=f"Intervalo em {unit}")
            field.changed.connect(lambda value, n=name: self._type_interval(n, value))
            self.times[name] = field
            fields.append(field)
        self.custom = box(col(self.slider, row(*fields, spacing=4), spacing=8))
        return Card("Velocidade", self.speed, self.custom, self.speed_note)

    def _place_card(self) -> Card:
        self.place = Segmented([("cursor", "No mouse"), ("fixed", "Ponto fixo"),
                                ("sequence", "Vários pontos")], name="Onde clicar")
        self.place.changed.connect(self._pick_place)
        self.x = NumField("0", -99_999, 99_999, width=76, name="Posição X")
        self.y = NumField("0", -99_999, 99_999, width=76, name="Posição Y")
        self.x.changed.connect(lambda v: self._set("pos_x", v))
        self.y.changed.connect(lambda v: self._set("pos_y", v))
        for field in (self.x, self.y):
            field.layout().takeAt(field.layout().count() - 1)
        self.fixed = box(row(self.x, self.y, *self._pick_buttons(self._fixed_picked), 1, spacing=8))
        self.points = col(spacing=6)
        self.together = SwitchLine("Clicar em todos ao mesmo tempo")
        self.together.changed.connect(lambda on: setattr(self.app, "simultaneous", on))
        self.many = box(col(self.points, row(*self._pick_buttons(self._add_point), 1, spacing=8), self.together,
                            spacing=10))
        return Card("Onde clicar", self.place, self.fixed, self.many)

    def _pick_buttons(self, done) -> list[Btn]:
        return [Btn("Marcar na tela", icon="target", on_click=lambda: self.window_.capture.point(done)),
                Btn("Em 3 s", icon="wait", on_click=lambda: self.window_.capture.after_countdown(done),
                    tip="Usa o lugar onde o mouse estiver daqui a 3 segundos")]

    def _until_card(self) -> Card:
        self.until = Segmented([("infinite", "Eu parar"), ("hold", "Soltar a tecla"), ("count", "Quantidade"),
                                 ("time", "Tempo")],
                               name="Clicar até")
        self.until.changed.connect(self._pick_until)
        self.count = NumField("100", 1, 99_999_999, "cliques", width=120, name="Quantidade de cliques")
        self.count.changed.connect(lambda v: self._set("rep_count", v))
        self.seconds = NumField("60", 1, 999_999, "segundos", width=120, name="Segundos clicando")
        self.seconds.changed.connect(lambda v: self._set("rep_seconds", v))
        self.hold_note = label("", "small")
        return Card("Clicar até", self.until, self.count, self.seconds, self.hold_note)

    def _more_card(self) -> Collapse:
        self.button = Segmented([("left", "Esquerdo"), ("middle", "Meio"), ("right", "Direito")],
                                name="Botão do mouse")
        self.button.changed.connect(lambda v: self._set("mouse_button", v))
        self.kind = Segmented([("single", "Simples"), ("double", "Duplo")], name="Tipo de clique")
        self.kind.changed.connect(lambda v: self._set("click_type", v))
        self.burst = NumField("1", 1, 100, "cliques de cada vez", width=70, name="Cliques de cada vez")
        self.burst.changed.connect(lambda v: self._set("burst", v))
        self.humanize = SwitchLine("Variar o ritmo", hint="Os intervalos mudam um pouco, como numa pessoa.")
        self.humanize.changed.connect(lambda on: self._toggle("humanize", on))
        self.humanize_pct = NumField("10", 1, 90, "% de variação", width=70, name="Variação do ritmo")
        self.humanize_pct.changed.connect(lambda v: self._set("humanize_pct", v))
        self.jitter = SwitchLine("Variar o lugar", hint="Cada clique cai um pouco ao lado do anterior.")
        self.jitter.changed.connect(lambda on: self._toggle("jitter", on))
        self.jitter_px = NumField("5", 1, 500, "pixels em volta", width=70, name="Variação do lugar")
        self.jitter_px.changed.connect(lambda v: self._set("jitter_px", v))
        self.dot = SwitchLine("Mostrar um ponto azul onde clica")
        self.dot.changed.connect(lambda on: self._set("overlay", on))
        self.target = Btn("Escolher janela", icon="window", on_click=self._pick_window)
        self.no_target = Btn(kind="mini", icon="x", tip="Deixar de usar a janela",
                             on_click=lambda: self._target_picked(0, ""))
        content = box(col(
            col(label("Botão do mouse", "mut"), self.button, spacing=6),
            col(label("Tipo de clique", "mut"), self.kind, spacing=6),
            self.burst, self.humanize, self.humanize_pct, self.jitter, self.jitter_px, self.dot,
            col(label("Clicar dentro de uma janela", "mut"), row(self.target, self.no_target, 1, spacing=4),
                label("Manda os cliques para ela mesmo atrás de outras. Alguns jogos não aceitam.", "small"),
                spacing=6),
            spacing=12, margins=(0, 8, 0, 8)))
        self.more = Collapse("Mais opções", content)
        return self.more

    def _live_card(self) -> Card:
        self.hero = Hero()
        self.clicks, self.elapsed = label("0", "count", wrap=False), label("0:00", "count", wrap=False)
        self.rate = label("", "small", wrap=False)
        self.start = Btn("Começar", "primary", on_click=self.app.click_button)
        counters = row(col(self.clicks, label("cliques", "small"), spacing=0),
                       col(self.elapsed, label("de duração", "small"), spacing=0), 1, spacing=34)
        self.live = Card("", self.hero, counters, self.rate, self.start, fill="side", spacing=14)
        self.live.body.setStretch(0, 1)
        self.live.setMinimumHeight(500)
        return self.live

    # ── mudanças ───────────────────────────────────────────────
    def _set(self, name: str, value) -> None:
        setattr(self.app.script, name, value)

    def _toggle(self, name: str, on: bool) -> None:
        self._set(name, on)
        self._show_options()

    def _pick_speed(self, key: str) -> None:
        self._custom = key == "other"
        if not self._custom:
            self.app.set_interval(int(key))
        self._show_speed()

    def _slide(self, position: int) -> None:
        ms = round(math.exp(LOG_SLOWEST * (1 - position / SLIDER_MAX)))
        self.app.set_interval(ms if ms < 100 else round(ms, -1) if ms < 1000 else round(ms, -2))
        self._show_speed(move_slider=False)

    def _type_interval(self, name: str, value: str) -> None:
        self._set(name, value)
        self._show_speed(fill_times=False)

    def _pick_place(self, mode: str) -> None:
        self._set("pos_mode", mode)
        self._show_options()

    def _pick_until(self, mode: str) -> None:
        self._set("rep_mode", mode)
        self._show_options()
        self._show_state()

    def _fixed_picked(self, got) -> None:
        self.app.script.pos_x, self.app.script.pos_y = str(got.x), str(got.y)
        self._show_options()

    def _add_point(self, got) -> None:
        self.app.script.seq_positions.append({"x": got.x, "y": got.y, "delay_ms": 0})
        self._show_points()

    def _drop_point(self, index: int) -> None:
        del self.app.script.seq_positions[index]
        self._show_points()

    def _pick_window(self) -> None:
        self.window_.pick_window(self._target_picked)

    def _target_picked(self, hwnd: int, title: str) -> None:
        self.app.set_target(hwnd, title)
        self._show_options()

    # ── exibição ───────────────────────────────────────────────
    def _script_changed(self) -> None:
        self._custom = str(self.app.interval_ms()) not in SPEED_NOTES
        self._show_speed()
        self._show_points()
        self._show_options()
        self._show_state()

    def _show_speed(self, move_slider: bool = True, fill_times: bool = True) -> None:
        ms = self.app.interval_ms()
        self.speed.set("other" if self._custom else str(ms))
        self.custom.setVisible(self._custom)
        self.speed_note.setText(pace(ms) if self._custom else SPEED_NOTES[str(ms)])
        if move_slider:
            self.slider.blockSignals(True)
            self.slider.setValue(round(SLIDER_MAX * (1 - min(1, math.log(ms) / LOG_SLOWEST))))
            self.slider.blockSignals(False)
            self.slider.update()
        if fill_times:
            for name, field in self.times.items():
                field.set(getattr(self.app.script, name))

    def _show_options(self) -> None:
        s = self.app.script
        self.place.set(s.pos_mode)
        self.fixed.setVisible(s.pos_mode == "fixed")
        self.many.setVisible(s.pos_mode == "sequence")
        self.together.set(self.app.simultaneous)
        self.x.set(s.pos_x)
        self.y.set(s.pos_y)
        self.until.set(s.rep_mode)
        self.count.setVisible(s.rep_mode == "count")
        self.seconds.setVisible(s.rep_mode == "time")
        self.hold_note.setVisible(s.rep_mode == "hold")
        self.count.set(s.rep_count)
        self.seconds.set(s.rep_seconds)
        self.button.set(s.mouse_button)
        self.kind.set(s.click_type)
        self.burst.set(s.burst)
        self.humanize.set(s.humanize)
        self.humanize_pct.set(s.humanize_pct)
        self.humanize_pct.setVisible(bool(s.humanize))
        self.jitter.set(s.jitter)
        self.jitter_px.set(s.jitter_px)
        self.jitter_px.setVisible(bool(s.jitter))
        self.dot.set(s.overlay)
        title = self.app.target_title or "Janela sem título"
        chosen = bool(self.app.target_hwnd)
        self.target.set_look((title[:30] + "…" if len(title) > 30 else title) if chosen else "Escolher janela")
        self.no_target.setVisible(chosen)
        self.more.refresh()

    def _show_points(self) -> None:
        clear(self.points)
        points = self.app.script.seq_positions
        for i, point in enumerate(points):
            wait = NumField(point.get("delay_ms", 0), 0, 3_600_000, "ms de espera", width=76,
                            name=f"Espera do ponto {i + 1}")
            wait.changed.connect(lambda v, p=point: p.update(delay_ms=int(number(v))))
            where = label(f"{i + 1}.  {point.get('x')}, {point.get('y')}", "", wrap=False)
            where.setMinimumWidth(118)
            self.points.addWidget(box(row(where, wait, Btn(
                kind="mini", icon="trash", tip="Remover ponto", on_click=lambda n=i: self._drop_point(n)), spacing=8)))
        if not points:
            self.points.addWidget(label("Marque os lugares na ordem em que devem ser clicados.", "mut"))

    def _show_state(self) -> None:
        on = self.app.clicking
        key = self.app.prefs.hk_clk.upper()
        waiting = self.app.waiting and self.window_.pages.current is self
        self.start.set_look("Parar" if on else "Cancelar" if waiting else "Segure a tecla" if self.app.hold_mode
                            else "Começar", key=key, danger=on)
        self.hold_note.setText(f"Segure {key} para clicar e solte para parar." if key else
                               "Escolha em Ajustes a tecla de “Começar a clicar”.")
        self.hero.set_running(on, self.app.interval_ms())
        self._samples.clear()
        self._clock.start() if on else self._clock.stop()
        self._show_counters()

    def _show_counters(self) -> None:
        app = self.app
        self.clicks.setText(f"{app.clicks:,}".replace(",", "."))
        if app.clicking:
            spent = int(app.elapsed)
            hours, rest = divmod(spent, 3600)
            self.elapsed.setText(f"{hours}:{rest // 60:02}:{rest % 60:02}" if hours else f"{rest // 60}:{rest % 60:02}")
            now = time.monotonic()
            self._samples.append((now, app.clicks))
            while now - self._samples[0][0] > 1.05:
                self._samples.popleft()
            since, before = self._samples[0]
            rate = round((app.clicks - before) / (now - since)) if now > since else 0
            self.rate.setText(f"{rate} por segundo")
        else:
            self.rate.setText("Os números do último uso ficam aqui." if app.clicks else "Pronto para começar.")
