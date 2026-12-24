"""Painéis que abrem sobre a janela: escolher ação, editar itens, exemplos e confirmações."""
from __future__ import annotations

import copy
import unicodedata
from collections.abc import Callable, Iterable
from datetime import date, datetime

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, QTime, QTimer
from PySide6.QtGui import QFontMetricsF, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QDateEdit, QFileDialog, QGridLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QProgressBar, QTimeEdit, QWidget)

from core import paths, screen_reader
from core.macro_schema import MacroStep
from core.scheduler import ScheduleRule
from core.targets import Target, get_browser_url_from_hwnd, get_foreground_window_info
from core.windows import list_visible_windows
from studio.forms import Form
from studio.review import Issue
from studio.schema import (ACTIONS, CATEGORIES, STEP_FIELDS, F, build_step, clean, problem, start_values)
from studio.theme import color, font, mix, paint_icon
from studio.widgets import (HAND, Anim, Btn, Empty, RuleRow, Segmented, Sheet, SwitchLine, _EnterMixin, box, clear, col,
                            label, row)
from ui.templates import CATEGORIES_ORDER, TEMPLATES, Template
from ui.theme import PIX_KEY, PIX_OWNER

WEEKDAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}


def plain(text: str) -> str:
    """Minúsculas e sem acento, para a busca achar "variável" quando se digita "variavel"."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def confirm(window, title: str, text: str, ok: str, on_yes: Callable[[], None], danger: bool = True) -> Sheet:
    sheet = Sheet(window, title, 440)
    sheet.add(label(text, "mut"))
    sheet.buttons(ok, danger=danger)
    return sheet.open(lambda _yes: on_yes())


def message(window, title: str, text: str) -> Sheet:
    sheet = Sheet(window, title, 440)
    sheet.add(label(text, "mut"))
    sheet.buttons("Entendi", cancel="")
    return sheet.open()


class ReviewSheet(Sheet):
    """O que pode dar errado no macro, antes de executar. Resultado: True para executar mesmo assim."""

    SHOWN = 6

    def __init__(self, window, issues: list[Issue], edit: Callable[[int], None]) -> None:
        super().__init__(window, "Confira antes de executar", 560, "O macro pode não funcionar como você espera.")
        for issue in issues[:self.SHOWN]:
            self.add(RuleRow("", issue.text, actions=[
                ("edit", "Abrir o passo", lambda n=issue.step: (self.cancel(), edit(n)))] if issue.step >= 0 else []))
        if len(issues) > self.SHOWN:
            self.add(label(f"E mais {len(issues) - self.SHOWN}.", "mut"))
        self.body.addStretch(1)
        self.buttons("Executar mesmo assim", cancel="Voltar")


class ReaderSheet(Sheet):
    """Oferece a leitura de tela, explica por que ela é à parte e baixa ali mesmo.

    `why`: o que precisa dela. `then`: o que fazer depois de baixar, com o texto do botão.
    `skip`: seguir sem baixar. Resultado: True depois de instalada.
    """

    def __init__(self, window, why: str = "", then: tuple[str, Callable[[], None]] | None = None,
                 skip: Callable[[], None] | None = None) -> None:
        super().__init__(window, "Baixar a leitura de tela?", 540)
        self.app = window.app
        self._then = then
        size = screen_reader.package().size / 1e6
        self._texts = [label(why)] if why else []
        self._texts += [
            label("Ela junta dois programas gratuitos: o OpenCV, que acha imagens, e o Tesseract, que lê textos.", "mut"),
            label("Por que não vem junto? São programas grandes, e muitos macros não usam. Assim o app instala mais "
                  "rápido, ocupa menos espaço e só liga a leitura quando um macro precisa.", "mut"),
            label(f"São {size:.0f} MB, uma vez só. Depois funciona sem internet, e a leitura é feita no seu próprio "
                  "computador.", "mut")]
        self.status = label("", "mut")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        for item in (*self._texts, self.status, self.bar):
            self.add(item)
        self.body.addStretch(1)
        self.skip = Btn("Executar sem baixar", on_click=lambda: (self.cancel(), skip()))
        self._can_skip = skip is not None
        self.close_button = Btn(on_click=self.cancel)
        self.footer.addWidget(self.skip)
        self.footer.addWidget(self.close_button)
        self.ok = self.buttons("Baixar", cancel="")
        self.app.reader_changed.connect(self._show_state)
        self._show_state()

    def _show_state(self) -> None:
        percent, error = self.app.reader_progress, self.app.reader_error
        ready, busy = self.app.reader_ready(), percent is not None
        for text in self._texts:
            text.setVisible(not (ready or busy))
        self.bar.setVisible(busy)
        self.bar.setValue(percent or 0)
        self.skip.setVisible(self._can_skip and not (ready or busy))
        self.close_button.set_look("Fechar" if ready or busy else "Agora não")
        self.close_button.setVisible(not ready or self._then is not None)
        self.ok.setEnabled(not busy)
        self.status.setVisible(bool(ready or busy or error))
        if ready:
            self.heading.setText("Leitura de tela instalada")
            self.status.setText("Pronto! Ela só liga quando um macro usar.")
            self.ok.set_look(self._then[0] if self._then else "Fechar")
        elif busy:
            self.heading.setText("Baixando a leitura de tela")
            self.status.setText(f"{percent}%. Pode fechar este painel: o download continua."
                                if percent < 100 else "Instalando…")
            self.ok.set_look("Baixando…")
        else:
            self.heading.setText("Baixar a leitura de tela?")
            self.status.setText(error)
            self.ok.set_look("Tentar de novo" if error else "Baixar")

    def accept(self) -> None:
        if self.app.reader_ready():
            self.close_with(True)
            if self._then:
                self._then[1]()
        elif self.app.reader_progress is None:
            self.app.download_reader()


# ─────────────────────────────────────────────────────────────
# Escolher ação
# ─────────────────────────────────────────────────────────────
class _Tile(_EnterMixin, QAbstractButton):
    """Cartão de ação: ícone colorido, nome e explicação."""

    def __init__(self, icon: str, shade: str, title: str, text: str) -> None:
        super().__init__()
        self._icon, self._shade, self._text = icon, shade, text
        self._hover = Anim(self)
        self.setText(title)
        self.setCursor(HAND)
        self.setMinimumHeight(74)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = max(self._hover.value, float(self.hasFocus()))
        area = QRectF(self.rect()).adjusted(.5, 2.5, -.5, -.5).translated(0, -2 * self._hover.value)
        painter.setBrush(mix("card", "row_h", hover))
        painter.setPen(QPen(mix("line", self._shade, hover), 1))
        painter.drawRoundedRect(area, 10, 10)
        paint_tag(painter, self._icon, self._shade, 12, area.top() + 12)
        painter.setPen(color("ink"))
        painter.setFont(font(14, 600))
        painter.drawText(QRectF(54, area.top() + 9, self.width() - 62, 20), Qt.AlignmentFlag.AlignVCenter, self.text())
        painter.setPen(color("mut"))
        painter.setFont(font(12))
        painter.drawText(QRectF(54, area.top() + 29, self.width() - 64, 38), Qt.TextFlag.TextWordWrap, self._text)


def paint_tag(painter: QPainter, icon: str, shade: str, x: float, y: float) -> None:
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color(shade, .18))
    painter.drawRoundedRect(QRectF(x, y, 30, 30), 8, 8)
    paint_icon(painter, icon, x + 6, y + 6, color(shade), 18)
    painter.restore()


class ActionSheet(Sheet):
    """Busca e escolhe o tipo de passo. Resultado: o nome da ação."""

    def __init__(self, window) -> None:
        super().__init__(window, "Adicionar passo", 760)
        self.search = QLineEdit()
        self.search.setPlaceholderText("O que você quer fazer? Ex.: esperar, clicar, tecla")
        self.search.textChanged.connect(self._filter)
        self.add(self.search)
        self._groups: list[tuple[QLabel, QGridLayout, QWidget, list[tuple[_Tile, str]]]] = []
        for category, title in CATEGORIES.items():
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 4)
            grid.setSpacing(8)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            tiles = []
            for name, action in ACTIONS.items():
                if action.category == category:
                    tile = _Tile(action.icon, category, action.label, action.text)
                    tile.clicked.connect(lambda _c=False, n=name: self.close_with(n))
                    tiles.append((tile, plain(f"{action.label} {action.text} {name} {title}")))
            heading, holder = label(title, "mut"), box(grid)
            self.add(heading, holder)
            self._groups.append((heading, grid, holder, tiles))
        self.none = label("Nenhuma ação com esse nome.", "mut")
        self.add(self.none)
        self.body.addStretch(1)
        self._filter("")

    def _filter(self, text: str) -> None:
        words = plain(text).split()
        found = 0
        for heading, grid, holder, tiles in self._groups:
            shown = [tile for tile, about in tiles if all(word in about for word in words)]
            for tile, _about in tiles:
                grid.removeWidget(tile)
                tile.setVisible(tile in shown)
            for i, tile in enumerate(shown):
                grid.addWidget(tile, i // 2, i % 2)
            heading.setVisible(bool(shown))
            holder.setVisible(bool(shown))
            found += len(shown)
        self.none.setVisible(not found)

    def accept(self) -> None:
        """Enter escolhe a primeira ação da busca; sem busca, não há o que confirmar."""
        if not self.search.text().strip():
            return
        for *_rest, tiles in self._groups:
            for tile, _about in tiles:
                if tile.isVisible():
                    tile.click()
                    return


# ─────────────────────────────────────────────────────────────
# Editar itens
# ─────────────────────────────────────────────────────────────
class FormSheet(Sheet):
    """Edita um item descrito por campos. `build` monta e `check` aponta o que falta."""

    def __init__(self, window, title: str, schema: list, values: dict, build: Callable[[dict], object],
                 check: Callable[[object], str], ok: str = "Salvar", subtitle: str = "") -> None:
        super().__init__(window, title, 580, subtitle)
        self._build, self._check = build, check
        self.form = Form(schema, values, window)
        self.error = label("", "error")
        self.error.hide()
        self.add(self.form)
        self.body.addStretch(1)
        self.footer.insertWidget(0, self.error, 1)
        self.form.changed.connect(self.error.hide)
        self.buttons(ok)

    def accept(self) -> None:
        item = self._build(self.form.values)
        why = self._check(item)
        if why:
            self.error.setText(why)
            self.error.show()
        else:
            self.close_with(item)


def step_sheet(window, action: str, step: MacroStep | None = None) -> FormSheet:
    spec, schema = ACTIONS[action], STEP_FIELDS[action]
    return FormSheet(window, spec.label, schema, start_values(schema, MacroStep, step),
                     lambda values: build_step(action, values, step), lambda built: problem(action, built),
                     ok="Salvar" if step else "Adicionar", subtitle=spec.text)


def item_sheet(window, title: str, schema: list, cls, item, check: Callable[[object], str]) -> FormSheet:
    """Painel de condições de parada e avisos: guarda também os campos que não aparecem."""
    def build(values: dict):
        result = copy.deepcopy(item) if item is not None else cls()
        for name, value in clean(schema, cls, values).items():
            setattr(result, name, value)
        return result

    return FormSheet(window, title, schema, start_values(schema, cls, item), build, check)


class HotstringSheet(Sheet):
    def __init__(self, window, item: dict | None = None, taken: Iterable[str] = ()) -> None:
        super().__init__(window, "Editar atalho" if item else "Novo atalho", 520)
        item = item or {}
        self._item, self._taken = item, set(taken)
        self.trigger = QLineEdit(item.get("trigger", ""))
        self.trigger.setPlaceholderText(":oi:")
        self.text = QPlainTextEdit(item.get("expand", ""))
        self.text.setTabChangesFocus(True)
        self.text.setFixedHeight(120)
        self.force = SwitchLine("Digitar tecla por tecla", bool(item.get("force_type")),
                                "Para Roblox e apps que não aceitam colar.")
        self.error = label("", "error")
        self.add(col(label("Sigla", "mut"), self.trigger, label("Use dois-pontos para não disparar sem querer.", "small"),
                     spacing=6),
                 col(label("Vira este texto", "mut"), self.text, spacing=6), self.force, self.error)
        self.error.hide()
        self.buttons()

    def accept(self) -> None:
        trigger = self.trigger.text().strip()
        why = "Falta a sigla." if not trigger else "Falta o texto." if not self.text.toPlainText() else \
            f"Você já tem um atalho {trigger}." if trigger in self._taken else ""
        if why:
            self.error.setText(why)
            self.error.show()
            return
        self.close_with({"enabled": True} | self._item | {
            "trigger": trigger, "expand": self.text.toPlainText(), "force_type": self.force.switch.isChecked()})


class ScheduleSheet(Sheet):
    """Cria ou edita uma regra da agenda. Resultado: ScheduleRule."""

    def __init__(self, window, rule: ScheduleRule | None = None) -> None:
        super().__init__(window, "Editar horário" if rule else "Novo horário", 520)
        self._rule = rule or ScheduleRule()
        self.name = QLineEdit(self._rule.name)
        self.name.setPlaceholderText("Ex.: Coletar recompensa")
        self.freq = Segmented([("daily", "Todo dia"), ("weekly", "Dias da semana"), ("once", "Uma vez")],
                              self._rule.freq, "Repetição")
        self.freq.changed.connect(self._fit_freq)
        self.time = QTimeEdit(QTime.fromString(self._rule.time, "HH:mm"))
        self.time.setDisplayFormat("HH:mm")
        self.time.setFixedWidth(110)
        self.days = [Btn(day, "chip") for day in WEEKDAYS]
        for i, button in enumerate(self.days):
            button.setCheckable(True)
            button.setChecked(i in self._rule.weekdays)
            button._colors = lambda b=button: _day_colors(b)
        self.date = QDateEdit(QDate.fromString(self._rule.date, "yyyy-MM-dd") if self._rule.date
                              else QDate(date.today()))
        self.date.setDisplayFormat("dd/MM/yyyy")
        self.date.setFixedWidth(150)
        self.week = box(row(*self.days, 1, spacing=6))
        self.day = box(col(label("Dia", "mut"), self.date, spacing=6))
        target = F("macro", "macro_kind macro_target", "Macro")
        self.form = Form([target], {"macro_kind": self._rule.macro_kind, "macro_target": self._rule.macro_target}, window)
        self.error = label("", "error")
        self.error.hide()
        self.add(col(label("Nome", "mut"), self.name, spacing=6),
                 col(label("Repetir", "mut"), self.freq, spacing=6), self.week, self.day,
                 col(label("Horário", "mut"), self.time, spacing=6), self.form, self.error)
        self.buttons()
        self._fit_freq(self._rule.freq)

    def _fit_freq(self, freq: str) -> None:
        self.week.setVisible(freq == "weekly")
        self.day.setVisible(freq == "once")

    def _fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def accept(self) -> None:
        freq = self.freq.value
        weekdays = [i for i, button in enumerate(self.days) if button.isChecked()]
        when = datetime.combine(self.date.date().toPython(), self.time.time().toPython())
        target = self.form.values["macro_target"]
        if freq == "weekly" and not weekdays:
            self._fail("Escolha pelo menos um dia.")
        elif freq == "once" and when < datetime.now():
            self._fail("Esse dia e horário já passaram.")
        elif not target:
            self._fail("Escolha o arquivo do macro.")
        else:
            self.close_with(ScheduleRule(
                id=self._rule.id, name=self.name.text().strip(),
                enabled=self._rule.enabled or freq == "once",      # a de uma vez só se desliga depois de rodar
                freq=freq,
                time=self.time.time().toString("HH:mm"), weekdays=weekdays,
                date=self.date.date().toString("yyyy-MM-dd") if freq == "once" else "",
                macro_kind=self.form.values["macro_kind"], macro_target=target))


def _day_colors(button: Btn):
    if button.isChecked():
        return color("blue"), color("#ffffff"), None
    return mix("field", "hover", button._hover.value), color("mut"), None


# ─────────────────────────────────────────────────────────────
# Janelas e destinos
# ─────────────────────────────────────────────────────────────
class WindowSheet(Sheet):
    """Lista as janelas abertas. Resultado: (identificador, título)."""

    def __init__(self, window) -> None:
        super().__init__(window, "Escolher janela", 520)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Procurar pelo título")
        self.list = col(spacing=6)
        self.add(self.search, self.list)
        buttons = []
        for hwnd, title in list_visible_windows():
            button = Btn(title if len(title) <= 58 else title[:57] + "…", icon="window")
            button.clicked.connect(lambda _c=False, found=(hwnd, title): self.close_with(found))
            buttons.append((button, plain(title)))
            self.list.addWidget(button)
        if not buttons:
            self.add(label("Nenhuma janela aberta foi encontrada.", "mut"))
        none = label("Nenhuma janela com esse título.", "mut")
        none.hide()
        self.add(none)
        self.body.addStretch(1)

        def search(text: str) -> None:
            for button, title in buttons:
                button.setVisible(plain(text) in title)
            none.setVisible(bool(buttons) and not any(plain(text) in title for _button, title in buttons))

        self.search.textChanged.connect(search)

    def accept(self) -> None:
        pass   # escolher é clicar numa janela


class TargetSheet(Sheet):
    """Destinos salvos para o passo "Abrir app, site ou janela". Resultado: o id."""

    KINDS = {"app": "Programa", "browser_url": "Site", "window_title": "Janela"}

    def __init__(self, window, current: str = "") -> None:
        super().__init__(window, "Escolher destino", 580, "Mostre o destino uma vez; o macro abre direto nele.")
        self.app, self._current = window.app, current
        self.list = col(spacing=8)
        self.add(self.list)
        self.body.addStretch(1)
        self.footer.addWidget(Btn("Cancelar", on_click=self.cancel))
        self.footer.addWidget(Btn("Mostrar novo destino", icon="plus", on_click=self._capture))
        self._fill()

    def accept(self) -> None:
        pass

    def _fill(self) -> None:
        clear(self.list)
        targets = self.app.targets.get_all()
        for target in targets:
            line = RuleRow(self.KINDS.get(target.kind, "Destino"), target.name, target.url or target.exe_path or target.title_hint,
                           actions=[("edit", "Editar", lambda t=target: self._review(t)),
                                    ("trash", "Remover", lambda t=target: self._drop(t))])
            use = Btn("Usar", on_click=lambda t=target: self.close_with(t.id))
            line.layout().addWidget(use)
            self.list.addWidget(line)
        if not targets:
            self.list.addWidget(Empty("Nenhum destino salvo", "Clique em “Mostrar novo destino” e abra o app ou site."))

    def _drop(self, target: Target) -> None:
        confirm(self._window, f"Remover “{target.name}”?", "Passos que abrem este destino vão parar de funcionar.",
                "Remover", lambda: (self.app.targets.remove(target.id), self._store()))

    def _store(self) -> None:
        self.app._save("os destinos", lambda: self.app.targets.save(paths.TARGETS_PATH))
        self._fill()

    def _capture(self) -> None:
        self._window.hide()
        self.app.count_down("Abra o app, site ou janela", 3, self._captured)

    def _captured(self) -> None:
        info = get_foreground_window_info()
        self._window.show()
        self._window.activateWindow()
        if not info:
            self.app.toast.emit("Não encontrei a janela da frente. Tente de novo.", "error")
            return
        self._review(suggest_target(info))

    def _review(self, target: Target) -> None:
        sheet = Sheet(self._window, "Salvar destino", 480)
        name, exe = QLineEdit(target.name), QLineEdit(target.exe_path)
        sheet.add(col(label("Nome", "mut"), name, spacing=6))
        if target.url:
            sheet.add(label(target.url, "code"))
        if target.kind == "app":
            exe.setPlaceholderText("Sem ele, o macro não consegue abrir o app fechado")
            sheet.add(col(label("Programa (.exe)", "mut"),
                          row(exe, Btn("Procurar", icon="folder", on_click=lambda: _browse_exe(sheet, exe))), spacing=6))

        def save(_ok) -> None:
            target.name = name.text().strip() or "Sem nome"
            target.exe_path = exe.text().strip()
            if not self.app.targets.update(target):
                self.app.targets.add(target)
            self._store()

        sheet.buttons()
        sheet.open(save)


def _browse_exe(parent: QWidget, field: QLineEdit) -> None:
    path, _kind = QFileDialog.getOpenFileName(parent, "Escolher programa", "", "Programas (*.exe)")
    if path:
        field.setText(path)


def suggest_target(info: dict) -> Target:
    """Monta o destino a partir da janela que estava na frente."""
    title, process = info.get("title", ""), (info.get("process_name") or "").lower()
    url = get_browser_url_from_hwnd(info.get("hwnd", 0)) if process in BROWSERS else ""
    kind = "browser_url" if url else "app" if process else "window_title"
    exe = info.get("exe_path", "") if kind == "app" else ""
    if process == "applicationframehost.exe":
        exe = ""       # apps da Microsoft Store: este processo só desenha a janela
    name = title
    if url:
        for suffix in (" - Google Chrome", " - Microsoft Edge", " — Mozilla Firefox", " - Brave"):
            name = name.removesuffix(suffix)
        name = name.strip() or url
    return Target(name=name or process or "Janela sem título", kind=kind, url=url, exe_path=exe,
                  title_pattern=title if kind == "window_title" else "",
                  title_hint=title.split(" - ")[0].strip()[:50], process_hint=process)


# ─────────────────────────────────────────────────────────────
# Celular, apoio e exemplos
# ─────────────────────────────────────────────────────────────
class _Picture(QWidget):
    def __init__(self, picture: QPixmap, size: int) -> None:
        super().__init__()
        self._picture = picture
        self.setFixedHeight(size)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = self.height()
        area = QRectF((self.width() - size) / 2, 0, size, size)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color("#ffffff"))
        painter.drawRoundedRect(area, 14, 14)
        painter.drawPixmap(area.adjusted(8, 8, -8, -8).toRect(), self._picture)


def _copy_button(text: str, value: str) -> Btn:
    button = Btn(text, icon="copy")

    def copy_it() -> None:
        QGuiApplication.clipboard().setText(value)
        button.set_look("Copiado", icon="check")
        QTimer.singleShot(1600, button, lambda: button.set_look(text, icon="copy"))

    button.clicked.connect(copy_it)
    return button


def qr_picture(data: str) -> QPixmap:
    import qrcode
    code = qrcode.QRCode(box_size=1, border=1, error_correction=qrcode.constants.ERROR_CORRECT_M)
    code.add_data(data)
    code.make(fit=True)
    cells = code.get_matrix()
    side, scale = len(cells), 10
    image = QImage(side, side, QImage.Format.Format_RGB32)
    for y, line in enumerate(cells):
        for x, dark in enumerate(line):
            image.setPixel(x, y, 0xFF101112 if dark else 0xFFFFFFFF)
    return QPixmap.fromImage(image.scaled(side * scale, side * scale))


def qr_sheet(window) -> Sheet:
    ntfy = window.app.ntfy
    sheet = Sheet(window, "Conectar o celular", 460)
    sheet.add(label("1. Instale o app gratuito ntfy, da Play Store ou App Store.\n"
                    "2. Aponte a câmera para o código.", "mut"),
              _Picture(qr_picture(ntfy.subscribe_deeplink()), 236),
              label("Se a câmera não abrir o app, toque em + no ntfy e cole este endereço:", "small"),
              label(ntfy.topic_url(), "code"),
              label("Este endereço é secreto: quem o tiver pode comandar o app.", "small"))
    sheet.footer.addWidget(_copy_button("Copiar endereço", ntfy.topic_url()))
    sheet.buttons("Pronto", cancel="")
    return sheet.open()


def pix_sheet(window) -> Sheet:
    sheet = Sheet(window, "Apoiar o projeto", 440)
    sheet.add(label("O AutoClick PRO é grátis. Se ele ajudou, qualquer valor por PIX é bem-vindo.", "mut"),
              label(f"Recebido por {PIX_OWNER}", ""), label(PIX_KEY, "code"),
              label("No app do banco, escolha PIX e cole a chave.", "small"))
    sheet.footer.addWidget(_copy_button("Copiar chave", PIX_KEY))
    sheet.buttons("Fechar", cancel="")
    return sheet.open()


class _TemplateCard(_EnterMixin, QAbstractButton):
    KINDS = {"autoclick": "Clicar", "autokey": "Digitar", "macro": "Macro", "hotstring": "Atalho"}

    def __init__(self, template: Template) -> None:
        super().__init__()
        self._template = template
        self._hover = Anim(self)
        self.setText(template.name)
        self.setToolTip(template.warning)
        self.setCursor(HAND)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(126)

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(1)

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hover.to(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = max(self._hover.value, float(self.hasFocus()))
        area = QRectF(self.rect()).adjusted(.5, 3.5, -.5, -.5).translated(0, -3 * self._hover.value)
        painter.setBrush(mix("card", "row_h", hover))
        painter.setPen(QPen(mix("line", "focus", hover), 1))
        painter.drawRoundedRect(area, 12, 12)
        width = self.width() - 28
        painter.setPen(color("ink"))
        painter.setFont(font(15, 600))
        painter.drawText(QRectF(14, area.top() + 12, width - 70, 22), Qt.AlignmentFlag.AlignVCenter,
                         QFontMetricsF(font(15, 600)).elidedText(self.text(), Qt.TextElideMode.ElideRight, width - 74))
        painter.setPen(color("mut"))
        painter.setFont(font(12, 500))
        painter.drawText(QRectF(14, area.top() + 12, width, 22),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.KINDS[self._template.type])
        painter.setFont(font(13))
        painter.drawText(QRectF(14, area.top() + 38, width, 51), Qt.TextFlag.TextWordWrap, self._template.description)
        if self._template.warning:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color("vision"))
            painter.drawEllipse(QPointF(18, area.bottom() - 13), 3, 3)
            painter.setPen(color("vision"))
            painter.setFont(font(12))
            text = self._template.warning if "\n" not in self._template.warning else "Mostra o que ajustar antes de usar"
            painter.drawText(QRectF(28, area.bottom() - 22, width - 14, 18), Qt.AlignmentFlag.AlignVCenter,
                             QFontMetricsF(font(12)).elidedText(text, Qt.TextElideMode.ElideRight, width - 16))


class GallerySheet(Sheet):
    """Exemplos prontos. Resultado: o Template escolhido."""

    def __init__(self, window, welcome: bool = False) -> None:
        if welcome:
            super().__init__(window, "Bem-vindo ao AutoClick PRO", 820,
                             "Comece por um exemplo pronto ou feche e monte o seu.")
        else:
            super().__init__(window, "Exemplos", 820, "Escolha um e ajuste do seu jeito.")
        names = [(c, c.split(" ", 1)[1].replace("Hotstrings", "Atalhos")) for c in CATEGORIES_ORDER]
        self.tabs = Segmented(names, name="Categoria")
        self.tabs.changed.connect(self._show_category)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        self.cards: list[_TemplateCard] = []
        self.add(self.tabs, self.grid)
        self.body.addStretch(1)
        self.footer.addWidget(Btn("Começar do zero" if welcome else "Fechar", on_click=self.cancel))
        self._show_category(CATEGORIES_ORDER[0])

    def accept(self) -> None:
        pass

    def _show_category(self, category: str) -> None:
        for card in self.cards:
            self.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.cards = []
        for i, template in enumerate(t for t in TEMPLATES if t.category == category):
            card = _TemplateCard(template)
            card.clicked.connect(lambda _c=False, t=template: self.close_with(t))
            self.grid.addWidget(card, i // 2, i % 2)
            self.cards.append(card)


__all__ = ["ActionSheet", "FormSheet", "GallerySheet", "HotstringSheet", "ReviewSheet", "ScheduleSheet", "TargetSheet",
           "WindowSheet", "confirm", "item_sheet", "message", "paint_tag", "pix_sheet", "qr_sheet", "step_sheet"]
