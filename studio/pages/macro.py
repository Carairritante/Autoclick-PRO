"""Tela Macros: lista de passos, execução, variáveis e condições de parada."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QWidget

from core.macro_schema import MacroStep, StopCondition
from studio.dialogs import ActionSheet, confirm, item_sheet, paint_tag, step_sheet
from studio.schema import ACTIONS, STOP_FIELDS, Action, side_note, stop_problem, stop_summary, summary
from studio.theme import color, font, mix, paint_icon
from studio.widgets import (Anim, Btn, Card, Collapse, Empty, NumField, Page, RuleRow, Segmented, Select, SwitchLine,
                            box, clear, col, label, row)

SPEEDS = [("0.5", "Metade da velocidade"), ("1", "Velocidade normal"), ("2", "2× mais rápido"),
          ("4", "4× mais rápido")]
UNKNOWN = Action("Passo", "note", "note", "")


def block_problems(steps: list[MacroStep]) -> dict[int, str]:
    """Passos de "Se" sem par, com o que falta em cada um."""
    problems, open_blocks = {}, []
    for index, step in enumerate(steps):
        if step.action == "if":
            open_blocks.append(index)
        elif step.action in ("else", "endif") and not open_blocks:
            problems[index] = "falta o “Se” antes"
        elif step.action == "endif":
            open_blocks.pop()
    return problems | {index: "falta o “Fim do se”" for index in open_blocks}


def indents(steps: list[MacroStep]) -> list[int]:
    """Recuo de cada passo dentro dos blocos "Se"."""
    levels, level = [], 0
    for step in steps:
        if step.action in ("else", "endif"):
            level = max(0, level - 1)
        levels.append(min(level, 6))
        if step.action in ("if", "else"):
            level += 1
    return levels


class StepList(QWidget):
    """Lista desenhada à mão: só pinta o que aparece, então aguenta macros de milhares de passos."""

    edit = Signal(int)
    HEIGHT = 54
    PAIRS = ("else", "endif")            # não têm nada para editar
    ACTIONS = [("trash", "Remover"), ("copy", "Duplicar"), ("edit", "Editar")]   # da direita para a esquerda

    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.selected = self._over = self._running = -1
        self._over_action = -1
        self._press: QPoint | None = None
        self._drag = -1
        self._drag_y = 0
        self._levels: list[int] = []
        self._hover = Anim(self, ms=160)
        self._flash = Anim(self, ms=900)
        self._flashed: range = range(0)
        self._shown: list[MacroStep] = []
        self._problems: dict[int, str] = {}
        self._count = 0
        self._scroll_timer = QTimer(self, interval=16)
        self._scroll_timer.timeout.connect(self._auto_scroll)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Passos do macro")
        app.steps_changed.connect(self.reload)
        app.step_active.connect(self.show_running)
        self.reload()

    # ── dados ──────────────────────────────────────────────────
    @property
    def steps(self) -> list[MacroStep]:
        return self.app.steps

    def reload(self) -> None:
        before, self._shown = self._shown, list(self.steps)
        self._count = len(self.steps)
        added = self._count - len(before)
        self._levels, self._problems = indents(self.steps), block_problems(self.steps)
        self._press, self._drag = None, -1        # a lista mudou no meio de um arraste
        self._scroll_timer.stop()
        self.selected = min(self.selected, self._count - 1)
        self._over = -1
        self.setFixedHeight(max(1, self._count * self.HEIGHT))
        if added > 0:
            first = next((i for i, (old, new) in enumerate(zip(before, self._shown)) if old != new), len(before))
            self._flashed = range(first, first + added)
            self._flash.jump(1)
            self._flash.to(0)
        self.update()

    def show_running(self, index: int) -> None:
        self._running = index
        if index >= 0 and self._drag < 0:
            self._reveal(index)
        self.update()

    def _scroller(self) -> QScrollArea | None:
        parent = self.parentWidget()
        return parent.parentWidget() if parent and isinstance(parent.parentWidget(), QScrollArea) else None

    def _reveal(self, index: int) -> None:
        scroller = self._scroller()
        if scroller:
            scroller.ensureVisible(0, index * self.HEIGHT + self.HEIGHT // 2, 0, self.HEIGHT)

    def select(self, index: int) -> None:
        if self.steps:
            self.selected = max(0, min(len(self.steps) - 1, index))
            self._reveal(self.selected)
            self.update()

    # ── mouse ──────────────────────────────────────────────────
    def _row_at(self, y: float) -> int:
        index = int(y // self.HEIGHT)
        return index if 0 <= index < len(self.steps) else -1

    def _action_at(self, x: float) -> int:
        place = int((self.width() - 10 - x) // 32)
        return place if 0 <= place < len(self.ACTIONS) and x < self.width() - 10 else -1

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        point = event.position().toPoint()
        if self._press is not None and self._drag < 0 and (point - self._press).manhattanLength() > 8:
            self._drag = self._row_at(self._press.y())
            self._scroll_timer.start()
        if self._drag >= 0:
            self._drag_y = point.y()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
            return
        over, action = self._row_at(point.y()), self._action_at(point.x())
        if over != self._over:
            self._hover.jump(0)
            self._hover.to(1)
        if (over, action) != (self._over, self._over_action):
            self._over, self._over_action = over, action
            self.setToolTip("" if over < 0 else self.ACTIONS[action][1] if action >= 0 else
                            " ".join(text for text, _strong in summary(self.steps[over], self._target_name)))
            self.setCursor(Qt.CursorShape.PointingHandCursor if action >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._over = self._over_action = -1
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        index = self._row_at(event.position().y())
        action = self._action_at(event.position().x())
        self.selected = index
        self.update()
        if index < 0:
            return
        if action >= 0:
            self._act(self.ACTIONS[action][0], index)
        else:
            self._press = event.position().toPoint()

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        self._press = None
        if self._drag >= 0:
            source, target = self._drag, self._drop_index()
            self._drag = -1
            self._scroll_timer.stop()
            self.unsetCursor()
            if self.app.move_step(source, target):
                self.selected = target
            self.update()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        index = self._row_at(event.position().y())
        if index >= 0 and self._action_at(event.position().x()) < 0:
            self._press = None
            self.edit.emit(index)

    def _drop_index(self) -> int:
        return max(0, min(len(self.steps) - 1, int(self._drag_y // self.HEIGHT)))

    def _auto_scroll(self) -> None:
        """Rola a lista quando o passo é arrastado até a borda."""
        scroller = self._scroller()
        if not scroller:
            return
        y = self.mapTo(scroller.viewport(), QPoint(0, self._drag_y)).y()
        push = -10 if y < 30 else 10 if y > scroller.viewport().height() - 30 else 0
        bar = scroller.verticalScrollBar()
        before = bar.value()
        bar.setValue(before + push)
        if bar.value() != before:
            self._drag_y += bar.value() - before
            self.update()

    # ── teclado ────────────────────────────────────────────────
    def _act(self, what: str, index: int) -> None:
        if what == "trash":
            self.app.remove_step(index)
        elif what == "copy":
            self.app.duplicate_step(index)
            self.select(index + 1)
        else:
            self.edit.emit(index)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key, index = event.key(), self.selected
        alt = event.modifiers() & Qt.KeyboardModifier.AltModifier
        ctrl = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            target = index + (1 if key == Qt.Key.Key_Down else -1)
            if not alt or self.app.move_step(index, target):
                self.select(target)
        elif ctrl and key == Qt.Key.Key_Z:
            self.app.undo()
        elif index >= 0 and key == Qt.Key.Key_Delete:
            self._act("trash", index)
        elif index >= 0 and ctrl and key == Qt.Key.Key_D:
            self._act("copy", index)
        elif index >= 0 and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._act("edit", index)
        else:
            super().keyPressEvent(event)

    # ── desenho ────────────────────────────────────────────────
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        first = max(0, event.rect().top() // self.HEIGHT)
        last = min(len(self.steps), event.rect().bottom() // self.HEIGHT + 1)
        for index in range(first, last):
            if index != self._drag:
                self._paint_row(painter, index, index * self.HEIGHT)
        if self._drag >= 0:
            self._paint_drag(painter)

    def _paint_drag(self, painter: QPainter) -> None:
        target = self._drop_index()
        line = target * self.HEIGHT + (self.HEIGHT if target > self._drag else 0)
        painter.setPen(QPen(color("focus"), 2))
        painter.drawLine(8, max(1, min(self.height() - 1, line)), self.width() - 8, max(1, min(self.height() - 1, line)))
        painter.setOpacity(.94)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("#000000", .2))
        top = self._drag_y - self.HEIGHT // 2
        painter.drawRoundedRect(QRectF(4, top + 5, self.width() - 8, self.HEIGHT - 4), 10, 10)
        self._paint_row(painter, self._drag, top, lifted=True)
        painter.setOpacity(1)

    def _paint_row(self, painter: QPainter, index: int, top: int, lifted: bool = False) -> None:
        step = self.steps[index]
        action = ACTIONS.get(step.action, UNKNOWN)
        area = QRectF(.5, top + .5, self.width() - 1, self.HEIGHT - 5)
        running, over = index == self._running, index == self._over and self._drag < 0
        fill = color("now") if running else color("field") if index == self.selected or lifted else \
            mix("card", "row_h", self._hover.value) if over else color("card")
        if index in self._flashed and not running:
            fill = mix(fill, "now", self._flash.value)
        border = color("focus") if running or lifted else color("line2" if over else "line")
        painter.setBrush(fill)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(area, 10, 10)
        if index == self.selected and self.hasFocus():
            painter.setPen(QPen(color("focus"), 1.5))
            painter.drawRoundedRect(area.adjusted(1, 1, -1, -1), 9, 9)
        middle = area.center().y()
        painter.setPen(color("mut"))
        painter.setFont(font(13, 500, tabular=True))
        painter.drawText(QRectF(0, area.top(), 40, area.height()), Qt.AlignmentFlag.AlignCenter, str(index + 1))
        x = 44 + 22 * self._levels[index]
        paint_tag(painter, action.icon, action.category, x, middle - 15)
        right = self.width() - 14
        if over:
            painter.setOpacity(self._hover.value)
            for place, (icon, _tip) in enumerate(self.ACTIONS):
                if icon == "edit" and step.action in self.PAIRS:
                    continue
                spot = self.width() - 10 - 32 * (place + 1)
                if place == self._over_action:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(color("hover"))
                    painter.drawRoundedRect(QRectF(spot, middle - 15, 30, 30), 8, 8)
                paint_icon(painter, icon, spot + 6, middle - 9, color("ink" if place == self._over_action else "mut"), 18)
            painter.setOpacity(1)
            right = self.width() - 10 - 32 * len(self.ACTIONS) - 6
        else:
            problem = self._problems.get(index, "")
            note = problem or side_note(step)
            width = QFontMetricsF(font(13)).horizontalAdvance(note) + 4
            room = right - x - 42
            # Sem espaço para os dois, o passo importa mais que os detalhes dele
            if note and (problem or width + 12 + min(self._text_width(step), 130) <= room):
                painter.setFont(font(13))
                painter.setPen(color("red_text" if problem else "mut"))
                painter.drawText(QRectF(right - width, area.top(), width, area.height()),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, note)
                right -= width + 12
        self._paint_text(painter, step, x + 42, right, area)

    def _paint_text(self, painter: QPainter, step: MacroStep, x: float, right: float, area: QRectF) -> None:
        for text, strong in summary(step, self._target_name):
            face = font(14, 600 if strong else 400)
            metrics = QFontMetricsF(face)
            room = right - x
            if room < 14 or not text:
                break
            shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room)
            painter.setFont(face)
            painter.setPen(color("mut" if step.action == "note" else "ink"))
            painter.drawText(QPointF(x, area.center().y() + metrics.capHeight() / 2), shown)
            if shown != text:
                break
            x += metrics.horizontalAdvance(text) + 5

    def _text_width(self, step: MacroStep) -> float:
        return sum(QFontMetricsF(font(14, 600 if strong else 400)).horizontalAdvance(text) + 5
                   for text, strong in summary(step, self._target_name))

    def _target_name(self, target_id: str) -> str:
        target = self.app.targets.get_by_id(target_id)
        return target.name if target else ""


class MacroPage(Page):
    def __init__(self, window) -> None:
        super().__init__("Macros", "Grave o que você faz ou monte passo a passo.")
        self.window_, self.app = window, window.app
        app = self.app
        self.record = Btn("Gravar", icon="dot", on_click=lambda: app.toggle_recording(self.clicked_record))
        self.undo = Btn(kind="mini", icon="undo", tip="Desfazer (Ctrl+Z)", on_click=app.undo)
        self.wipe = Btn(kind="mini", icon="trash", tip="Apagar todos os passos", on_click=self._ask_clear)
        self.add = Btn("Adicionar passo", icon="plus", on_click=self.new_step)
        for button in (self.undo, self.wipe, self.record, self.add):
            self.head.addWidget(button)
        self.list = StepList(app)
        self.list.edit.connect(self.edit_step)
        self.empty = Empty("Nenhum passo ainda", "Aperte Gravar e faça a tarefa uma vez, ou adicione o primeiro passo.")
        self.empty.setMinimumHeight(240)
        holder = QWidget()
        holder.setObjectName("plain")
        holder.setLayout(col(self.list, 1, spacing=0, margins=(0, 0, 6, 0)))
        self.scroller = _ListScroller(holder)
        side = box(col(self._run_card(), self._stops_card(), self._more_card(), 1, spacing=14))
        side.setFixedWidth(318)
        self.stack.addLayout(row(col(self.empty, self.scroller, spacing=0), side, spacing=18), 1)
        app.script_changed.connect(self._fill)
        app.steps_changed.connect(self._show_steps)
        app.stops_changed.connect(self._show_stops)
        app.running_changed.connect(self._show_state)
        app.prefs_changed.connect(self._show_state)
        app.variable_changed.connect(self._show_variables)
        app.variables_cleared.connect(self._show_variables)
        self._fill()
        self._show_steps()
        self._show_stops()
        self._show_state()
        self._show_variables()

    # ── montagem ───────────────────────────────────────────────
    def _run_card(self) -> Card:
        app = self.app
        self.repeat = Segmented([("count", "Vezes"), ("infinite", "Até eu parar")], name="Repetir o macro")
        self.repeat.changed.connect(self._pick_repeat)
        self.count = NumField("1", 1, 9_999_999, "vezes", width=90, name="Repetições do macro")
        self.count.changed.connect(lambda v: self._set("macro_rep_count", v))
        self.speed = Select(SPEEDS, name="Velocidade do macro")
        self.speed.changed.connect(lambda v: self._set("macro_speed", v))
        self.run = Btn("Executar", "primary", on_click=app.toggle_macro)
        self.pause = Btn("Pausar", icon="pause", on_click=app.toggle_pause)
        self.next = Btn("Próximo passo", icon="step", on_click=app.next_step)
        self.running_name = label("", "small")
        return Card("Repetir", self.repeat, self.count, self.speed, self.running_name, self.run, self.pause, self.next,
                    fill="side")

    def _stops_card(self) -> Card:
        self.stops = col(spacing=8)
        add = Btn(kind="mini", icon="plus", tip="Nova condição de parada", on_click=lambda: self.edit_stop(None))
        head = row(label("Parar sozinho quando", "h2"), add, spacing=6)
        head.setStretch(0, 1)
        return Card("", head, self.stops)

    def _more_card(self) -> Collapse:
        app = self.app
        self.gap = NumField("1", 1, 3_600_000, "ms entre repetições", width=84, name="Espera entre repetições")
        self.gap.changed.connect(lambda v: self._set("macro_loop_delay", v))
        self.debug = SwitchLine("Um passo de cada vez", app.step_by_step, "Para achar onde o macro erra.")
        self.debug.changed.connect(lambda on: setattr(app, "step_by_step", on))
        self.notify = SwitchLine("Avisar quando terminar")
        self.notify.changed.connect(lambda on: self._set("macro_notify_done", on))
        self.keys = SwitchLine("Gravar também o teclado", app.record_keyboard)
        self.keys.changed.connect(lambda on: setattr(app, "record_keyboard", on))
        self.variables = label("", "code")
        content = box(col(self.gap, self.debug, self.notify, self.keys,
                          col(label("Variáveis da última execução", "mut"), self.variables, spacing=6),
                          spacing=10, margins=(0, 8, 0, 8)))
        self.more = Collapse("Mais opções", content)
        return self.more

    # ── mudanças ───────────────────────────────────────────────
    def _set(self, name: str, value) -> None:
        setattr(self.app.script, name, value)

    def _pick_repeat(self, mode: str) -> None:
        self._set("macro_rep_mode", mode)
        self.count.setVisible(mode == "count")

    def _ask_clear(self) -> None:
        confirm(self.window_, "Apagar todos os passos?", "Dá para voltar atrás em Desfazer.", "Apagar",
                self.app.clear_steps)

    def new_step(self) -> None:
        def picked(action: str) -> None:
            if action in ("else", "endif"):
                self._insert(MacroStep(action=action))
            else:
                step_sheet(self.window_, action).open(self._insert)

        ActionSheet(self.window_).open(picked)

    def _insert(self, step: MacroStep) -> None:
        """Entra depois do passo selecionado ou no fim."""
        place = self.list.selected + 1 if self.list.selected >= 0 else len(self.app.steps)
        # O “Se” já entra com o fim dele; o próximo passo cai entre os dois
        self.app.add_steps([step, MacroStep("endif")] if step.action == "if" else [step], place)
        self.list.select(place)

    def edit_step(self, index: int) -> None:
        step = self.app.steps[index]
        if step.action in ACTIONS and step.action not in ("else", "endif"):
            step_sheet(self.window_, step.action, step).open(lambda new: self.app.replace_step(index, new))

    def edit_stop(self, index: int | None) -> None:
        stops = self.app.stops
        item = None if index is None else stops[index]

        def save(result: StopCondition) -> None:
            if index is None:
                stops.append(result)
            else:
                stops[index] = result
            self.app.stops_changed.emit()

        item_sheet(self.window_, "Parar sozinho", STOP_FIELDS, StopCondition, item, stop_problem).open(save)

    def _drop_stop(self, index: int) -> None:
        def drop() -> None:
            del self.app.stops[index]
            self.app.stops_changed.emit()

        name = self.app.stops[index].label or "Sem nome"
        confirm(self.window_, f"Remover “{name}”?", "O macro deixa de parar sozinho por esta condição.", "Remover", drop)

    def clicked_record(self, step: MacroStep) -> bool:
        """O clique em "Parar" também é gravado; aqui se reconhece para tirá-lo do macro."""
        return self.window_.is_click_on(step, self.record)

    # ── exibição ───────────────────────────────────────────────
    def _fill(self) -> None:
        s = self.app.script
        self.list.selected = -1        # outro macro: o próximo passo entra no fim
        self.repeat.set(s.macro_rep_mode)
        self.count.set(s.macro_rep_count)
        self.count.setVisible(s.macro_rep_mode == "count")
        if s.macro_speed not in dict(SPEEDS):
            self.speed.set_options([*SPEEDS, (s.macro_speed, f"{s.macro_speed}×")])
        self.speed.set(s.macro_speed)
        self.gap.set(s.macro_loop_delay)
        self.notify.set(s.macro_notify_done)

    def _show_steps(self) -> None:
        some = bool(self.app.steps)
        self.empty.setVisible(not some)
        self.scroller.setVisible(some)
        self.wipe.setEnabled(some)
        self.undo.setEnabled(self.app.can_undo)

    def _show_stops(self) -> None:
        clear(self.stops)
        for i, stop in enumerate(self.app.stops):
            line = RuleRow("", stop.label or "Sem nome", stop_summary(stop), stop.enabled,
                           [("edit", "Editar", lambda n=i: self.edit_stop(n)),
                            ("trash", "Remover", lambda n=i: self._drop_stop(n))])
            line.toggled.connect(lambda on, sc=stop: setattr(sc, "enabled", on))
            self.stops.addWidget(line)
        if not self.app.stops:
            self.stops.addWidget(label("Por exemplo: quando aparecer a tela de fim de jogo.", "small"))

    def _show_state(self) -> None:
        app, prefs = self.app, self.app.prefs
        recording = app.recording or app.preparing
        self.record.set_look("Parar" if recording else "Gravar", key=prefs.hk_rec.upper(), danger=recording)
        self.run.set_look("Parar" if app.macro_running else "Executar", key=prefs.hk_macro.upper(),
                          danger=app.macro_running)
        self.running_name.setText(f"Executando “{app.external}”, sem abrir aqui." if app.macro_running and app.external
                                  else "")
        self.running_name.setVisible(bool(self.running_name.text()))
        self.pause.setVisible(app.macro_running)
        self.pause.set_look("Continuar" if app.paused else "Pausar", icon="play" if app.paused else "pause",
                            key=prefs.hk_pause.upper())
        self.next.setVisible(app.macro_running and app.debugging)

    def _show_variables(self, *_change) -> None:
        lines = [f"{name} = {value[:80]}" for name, value in self.app.variables.items()]
        self.variables.setText("\n".join(lines[-12:]) or "Nenhuma ainda")
        self.more.refresh()


class _ListScroller(QScrollArea):
    """Rolagem só da lista, para os botões de executar ficarem sempre à vista."""

    def __init__(self, content: QWidget) -> None:
        super().__init__()
        self.setObjectName("plain")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(content)
        self.setMinimumHeight(420)
