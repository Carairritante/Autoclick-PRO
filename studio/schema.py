"""Ações do macro e campos de cada painel de edição, sem depender de Qt.

Um `Field` diz como um valor aparece no painel e quais são seus limites.
`clean` aplica as mesmas regras a qualquer painel: passos do macro, condições
de parada e avisos do celular.
"""
from __future__ import annotations

import copy
import os
from collections.abc import Callable
from dataclasses import dataclass, field, fields as dataclass_fields

from core.macro_schema import MacroStep, StopCondition


@dataclass(frozen=True)
class Action:
    label: str
    icon: str
    category: str
    text: str           # explicação em linguagem simples


ACTIONS: dict[str, Action] = {
    "click": Action("Clicar", "click", "mouse", "Clica uma vez num ponto da tela."),
    "double_click": Action("Clicar duas vezes", "click", "mouse", "Dois cliques rápidos no mesmo ponto."),
    "right_click": Action("Clicar com o botão direito", "click", "mouse", "Abre menus de contexto."),
    "mouse_down": Action("Segurar o botão do mouse", "down", "mouse",
                         "Aperta e não solta. Use junto com “Soltar o botão do mouse”."),
    "mouse_up": Action("Soltar o botão do mouse", "up", "mouse", "Solta o botão que estava segurado."),
    "move": Action("Mover o mouse", "target", "mouse", "Leva o cursor até o ponto, sem clicar."),
    "drag": Action("Arrastar", "copy", "mouse", "Segura no início, leva até o fim e solta. Funciona em jogos."),
    "scroll": Action("Rolar a tela", "chevron", "mouse", "Gira a roda do mouse para cima ou para baixo."),
    "type": Action("Digitar texto", "type", "keyboard", "Escreve um texto. Aceita {ENTER}, {TAB} e {F1} a {F12}."),
    "key_press": Action("Apertar tecla", "key", "keyboard", "Uma tecla ou combinação, como ctrl+c."),
    "key_down": Action("Segurar tecla", "down", "keyboard",
                       "Aperta e não solta. Bom para andar em jogos. Use junto com “Soltar tecla”."),
    "key_up": Action("Soltar tecla", "up", "keyboard", "Solta a tecla que estava segurada."),
    "wait": Action("Esperar um tempo", "wait", "wait", "Pausa antes do próximo passo."),
    "wait_image": Action("Esperar uma imagem", "image", "wait", "Espera a imagem aparecer ou sumir da tela."),
    "wait_pixel": Action("Esperar uma cor", "drop", "wait",
                         "Espera um ponto da tela mudar de cor. Reage em cerca de 5 ms."),
    "wait_window": Action("Esperar uma janela", "window", "wait", "Espera um programa abrir."),
    "image_click": Action("Clicar numa imagem", "image", "vision", "Acha a imagem na tela e clica nela."),
    "click_text": Action("Clicar num texto", "text", "vision", "Acha uma palavra na tela e clica nela."),
    "pixel_check": Action("Conferir uma cor", "drop", "vision", "Olha a cor de um ponto e pode pular passos."),
    "ocr_read": Action("Ler texto da tela", "eye", "vision", "Lê uma região da tela e guarda numa variável."),
    "if": Action("Se", "branch", "logic", "Os passos até “Senão” ou “Fim do se” só rodam se a condição valer."),
    "else": Action("Senão", "branch", "logic", "O que fazer quando a condição não valer."),
    "endif": Action("Fim do se", "branch", "logic", "Fecha o bloco “Se”."),
    "call_macro": Action("Rodar outro macro", "macro", "logic", "Executa um perfil salvo ou um arquivo inteiro."),
    "set_var": Action("Mudar variável", "var", "variable", "Guarda ou calcula um valor para usar depois."),
    "clipboard_set": Action("Copiar um texto", "clip", "variable", "Põe um texto na área de transferência."),
    "clipboard_get": Action("Guardar o que foi copiado", "clip", "variable",
                            "Lê a área de transferência e guarda numa variável."),
    "http_request": Action("Chamar um site (API)", "globe", "integration",
                           "Envia dados para Discord, Telegram, Home Assistant e outros."),
    "open_target": Action("Abrir app, site ou janela", "window", "integration",
                          "Você mostra o destino uma vez e o macro vai direto a ele."),
    "fishing_pd_track": Action("Pescar seguindo o marcador", "fish", "fishing",
                               "Segura e solta o mouse para manter o marcador no alvo. Para Roblox e parecidos."),
    "note": Action("Anotação", "note", "note", "Não faz nada: só ajuda a organizar macros longos."),
}

CATEGORIES = {
    "mouse": "Mouse", "keyboard": "Teclado", "wait": "Esperar", "vision": "Ver a tela",
    "logic": "Decidir", "variable": "Variáveis", "integration": "Apps e sites",
    "fishing": "Pesca", "note": "Anotações",
}

BUTTONS = [("left", "Esquerdo"), ("right", "Direito"), ("middle", "Meio")]
COMPARE = [("==", "for igual a"), ("!=", "for diferente de"), ("<", "for menor que"), (">", "for maior que"),
           ("<=", "for até"), (">=", "for pelo menos"), ("contains", "contiver"), ("starts_with", "começar com")]
APPEAR = [("present", "Aparecer"), ("absent", "Sumir")]
MATCH_MODES = [("contains", "Contém"), ("exact", "Exatamente"), ("regex", "Padrão (regex)")]
VAR_OPS = [("set", "Definir como"), ("add", "Somar"), ("sub", "Subtrair"), ("mul", "Multiplicar por"),
           ("div", "Dividir por"), ("concat", "Juntar o texto"), ("from_clipboard", "Ler o que foi copiado"),
           ("to_clipboard", "Copiar para a área de transferência")]
LANGS = [("eng", "Inglês"), ("por", "Português"), ("spa", "Espanhol"), ("fra", "Francês"), ("deu", "Alemão"),
         ("ita", "Italiano"), ("jpn", "Japonês"), ("chi_sim", "Chinês"), ("kor", "Coreano"), ("rus", "Russo")]
METHODS = [(m, m) for m in ("GET", "POST", "PUT", "DELETE", "PATCH")]
COMMON_KEYS = ["enter", "tab", "escape", "space", "backspace", "delete", "up", "down", "left", "right", "home",
               "end", "pageup", "pagedown", *(f"f{n}" for n in range(1, 13)), "ctrl", "alt", "shift", "win",
               "ctrl+c", "ctrl+v", "ctrl+z", "ctrl+a"]

Values = dict[str, object]


@dataclass(frozen=True)
class Field:
    """Um campo do painel.

    kind: int, float, percent, line, long, bool, choice, segment, key, pos,
          color, image, region, window, macro, target ou info (só texto).
    names: atributos que o campo preenche. `when` esconde o campo; escondido,
    ele volta ao valor de fábrica.
    """
    kind: str
    names: tuple[str, ...]
    label: str
    help: str = ""
    options: list[tuple[str, str]] = field(default_factory=list)
    low: float = 0
    high: float = 9_999_999
    unit: str = ""
    when: Callable[[Values], bool] | None = None
    extra: bool = False          # aparece em "Mais opções"
    default: object = None       # valor sugerido em itens novos
    with_pos: bool = False       # cor: capturar também o ponto

    def visible(self, values: Values) -> bool:
        return self.when is None or self.when(values)


def F(kind: str, names: str, label: str, help: str = "", **options) -> Field:
    return Field(kind, tuple(names.split()), label, help, **options)


def _is(name: str, *accepted) -> Callable[[Values], bool]:
    return lambda values: values.get(name) in accepted


# ── campos que se repetem ─────────────────────────────────────
_POINT = F("pos", "x y", "Onde", "Vazio: onde o mouse estiver.")
_BUTTON = F("segment", "button", "Botão", options=BUTTONS)
_DELAY = F("int", "delay_ms", "Esperar antes deste passo", unit="ms", extra=True)
_REPEAT = F("int", "repeat", "Repetir este passo", low=1, unit="vezes", extra=True)
_COLOR = F("color", "color_rgb", "Cor", with_pos=True)
_TOLERANCE = F("int", "color_tolerance", "Tolerância da cor", "0 é a cor exata. De 20 a 40 aceita pequenas mudanças de luz.",
               high=255, extra=True)
_IMAGE = F("image", "image_data", "Imagem")
_SURE = F("percent", "image_threshold", "Semelhança mínima", "Diminua se a imagem não for encontrada.",
          low=50, high=100, unit="%", extra=True)
_LANG = F("choice", "ocr_lang", "Idioma do texto", options=LANGS)


def _timeout(name: str = "image_timeout_ms", low: int = 100, **options) -> Field:
    return F("int", name, options.pop("label", "Desistir depois de"), low=low, unit="ms", **options)


def _skip(name: str, label: str, **options) -> Field:
    return F("int", name, label, "0 segue em frente normalmente.", unit="passos", **options)


STEP_FIELDS: dict[str, list[Field]] = {
    "click": [_POINT, _BUTTON, _DELAY, _REPEAT],
    "double_click": [_POINT, _BUTTON, _DELAY, _REPEAT],
    "right_click": [_POINT, _DELAY, _REPEAT],
    "move": [F("pos", "x y", "Para onde"), _DELAY],
    "mouse_down": [_POINT, _BUTTON, _DELAY],
    "mouse_up": [_BUTTON, _DELAY],
    "drag": [F("pos", "x y", "Início"), F("pos", "x2 y2", "Fim"),
             F("int", "drag_duration_ms", "Duração", low=50, unit="ms"), _BUTTON, _DELAY],
    "scroll": [F("int", "scroll_dy", "Quanto rolar", "Positivo sobe, negativo desce.", low=-100, high=100),
               _POINT, F("bool", "scroll_smooth", "Rolar suave", "Mais fluido em navegadores e PDF."),
               _DELAY, _REPEAT],
    "type": [F("long", "text", "Texto", "Use {ENTER}, {TAB} e {F1} a {F12} para teclas, e {nome} para variáveis."),
             _DELAY],
    "key_press": [F("key", "key", "Tecla", "Combinações usam +, como ctrl+c.", default="enter"),
                  F("int", "repeat", "Apertar", low=1, unit="vezes"), _DELAY],
    "key_down": [F("key", "key", "Tecla", default="w"), _DELAY],
    "key_up": [F("key", "key", "Tecla", default="w"), _DELAY],
    "wait": [F("int", "delay_ms", "Tempo", "1000 ms é 1 segundo.", unit="ms", default=1000),
             F("int", "delay_ms_min", "Ou sortear, no mínimo", unit="ms", extra=True),
             F("int", "delay_ms_max", "E no máximo", "Com um máximo maior que zero, o app sorteia o tempo.",
               unit="ms", extra=True)],
    "wait_image": [_IMAGE, F("segment", "image_wait_for", "Esperar", options=APPEAR), _timeout(), _SURE, _DELAY],
    "wait_pixel": [F("pos", "x y", "Ponto"), _COLOR, F("segment", "image_wait_for", "Esperar", options=APPEAR),
                   _timeout(low=50), _TOLERANCE, _skip("image_skip_steps", "Se desistir, pular", extra=True), _DELAY],
    "wait_window": [F("window", "window_title", "Parte do título", "Por exemplo: Bloco de Notas."),
                    _timeout("window_timeout_ms"), _DELAY],
    "image_click": [_IMAGE, _timeout(), _skip("image_skip_steps", "Se não achar, pular"), _SURE, _DELAY, _REPEAT],
    "click_text": [F("line", "text_to_find", "Texto a procurar"),
                   F("segment", "text_match_mode", "Como procurar", options=MATCH_MODES),
                   F("bool", "text_use_region", "Procurar só numa região", "Muito mais rápido que a tela inteira."),
                   F("region", "x y ocr_w ocr_h", "Região", when=_is("text_use_region", True)),
                   _LANG, F("bool", "text_case_sensitive", "Diferenciar maiúsculas", extra=True),
                   _skip("text_skip_steps", "Se não achar, pular", extra=True), _DELAY, _REPEAT],
    "pixel_check": [F("pos", "x y", "Ponto"), _COLOR,
                    F("segment", "color_condition", "Pular passos se a cor",
                      options=[("match", "Bater"), ("no_match", "Não bater")]),
                    F("int", "skip_steps", "Quantos pular", unit="passos", default=1), _TOLERANCE, _DELAY],
    "ocr_read": [F("region", "x y ocr_w ocr_h", "Região"),
                 F("line", "ocr_var", "Guardar na variável", default="texto"), _LANG,
                 F("bool", "ocr_to_number", "Transformar em número"),
                 F("line", "ocr_whitelist", "Aceitar só estes caracteres", "Exemplo: 0123456789", extra=True), _DELAY],
    "if": [F("segment", "cond_type", "Verificar",
             options=[("var", "Variável"), ("image", "Imagem"), ("pixel", "Cor")]),
           F("line", "var_name", "Se a variável", when=_is("cond_type", "var"), default="contador"),
           F("choice", "cond_op", "", options=COMPARE, when=_is("cond_type", "var")),
           F("line", "cond_value", "Valor", "Use {nome} para comparar com outra variável.",
             when=_is("cond_type", "var")),
           F("image", "image_data", "Se a imagem", when=_is("cond_type", "image")),
           F("segment", "cond_op", "", when=_is("cond_type", "image"),
             options=[("present", "Estiver na tela"), ("absent", "Não estiver")]),
           F("percent", "image_threshold", "Semelhança mínima", low=50, high=100, unit="%", extra=True,
             when=_is("cond_type", "image")),
           F("pos", "x y", "Ponto", when=_is("cond_type", "pixel")),
           F("color", "color_rgb", "Cor", with_pos=True, when=_is("cond_type", "pixel")),
           F("segment", "cond_op", "", when=_is("cond_type", "pixel"),
             options=[("match", "For esta cor"), ("no_match", "Não for")]),
           F("int", "color_tolerance", "Tolerância da cor", high=255, extra=True, when=_is("cond_type", "pixel")),
           _DELAY],
    "else": [], "endif": [],
    "call_macro": [F("macro", "call_target_kind call_target", "Macro", "As variáveis são compartilhadas entre os dois."),
                   _DELAY],
    "set_var": [F("line", "var_name", "Variável", "Nomes que começam com $ continuam salvos depois de fechar o app.",
                  default="contador"),
                F("choice", "var_op", "O que fazer", options=VAR_OPS),
                F("line", "var_value", "Valor", "Use {nome} para usar outra variável.", default="0",
                  when=lambda v: v.get("var_op") != "from_clipboard"), _DELAY],
    "clipboard_set": [F("long", "var_value", "Texto a copiar",
                        "Use {nome} para incluir uma variável. Depois, a tecla ctrl+v cola."), _DELAY],
    "clipboard_get": [F("line", "var_name", "Guardar na variável", "Depois use {nome} em outros passos.",
                        default="copiado"), _DELAY],
    "http_request": [F("line", "http_url", "Endereço (URL)"), F("choice", "http_method", "Método", options=METHODS),
                     F("long", "http_body", "Conteúdo", 'JSON ou texto. Aceita {variavel}. Ex.: {"content": "{nome}"}'),
                     F("line", "var_name", "Guardar a resposta na variável", extra=True),
                     F("line", "http_save_status_var", "Guardar o código da resposta na variável",
                       "200 é sucesso; -1 é erro de rede.", extra=True),
                     F("long", "http_headers", "Cabeçalhos", "Um por linha, no formato Nome: valor.", extra=True),
                     F("segment", "http_auth_kind", "Autenticação", extra=True,
                       options=[("none", "Nenhuma"), ("bearer", "Token"), ("basic", "Usuário e senha")]),
                     F("line", "http_auth_value", "Token ou usuário:senha", "Fica salvo sem proteção no perfil.",
                       extra=True, when=_is("http_auth_kind", "bearer", "basic")),
                     F("int", "http_timeout_s", "Desistir depois de", low=1, unit="segundos", extra=True), _DELAY],
    "open_target": [F("target", "target_id", "Destino"),
                    F("int", "target_wait_s", "Esperar a janela por", low=1, unit="segundos"), _DELAY],
    "fishing_pd_track": [
        F("region", "x y ocr_w ocr_h", "Medidor", "Selecione o medidor inteiro."),
        F("color", "color_rgb", "Cor da guia", "A coluna fixa.", default=[85, 170, 255]),
        F("color", "fish_player_color", "Cor do marcador", "O que você controla.", default=[255, 255, 255]),
        F("color", "fish_target_color", "Cor do alvo", "O que o marcador deve seguir.", default=[25, 25, 25]),
        F("segment", "button", "Botão", options=BUTTONS[:2]),
        F("int", "image_timeout_ms", "Parar depois de", low=1000, unit="ms", default=60000),
        F("int", "color_tolerance", "Tolerância da cor", high=255, extra=True, default=5),
        F("float", "fish_kp", "Força da correção (kp)", low=.01, high=100, extra=True),
        F("float", "fish_kd", "Amortecimento (kd)", high=100, extra=True),
        F("float", "fish_pd_clamp", "Limite da correção", low=.01, high=100, extra=True),
        F("int", "fish_min_pixels", "Ignorar manchas menores que", low=1, unit="pixels", extra=True),
        F("float", "fish_wall_ratio", "Reforço perto da borda", "De 0 (desligado) a 0,5.", high=.5, extra=True),
        F("int", "fish_fps", "Leituras por segundo", "0 usa o máximo.", high=1000, extra=True), _DELAY],
    "note": [F("long", "text", "Texto da anotação")],
}

STOP_FIELDS = [
    F("line", "label", "Nome", "Aparece no aviso quando o macro parar."),
    F("segment", "type", "Parar quando", options=[("image", "Imagem aparecer"), ("pixel", "Cor bater"),
                                                  ("var", "Variável")]),
    F("image", "image_data", "Imagem", when=_is("type", "image")),
    F("percent", "image_threshold", "Semelhança mínima", low=50, high=100, unit="%", when=_is("type", "image")),
    F("pos", "x y", "Ponto", when=_is("type", "pixel")),
    F("color", "color_rgb", "Cor", with_pos=True, when=_is("type", "pixel")),
    F("int", "color_tolerance", "Tolerância da cor", high=255, when=_is("type", "pixel")),
    F("line", "var_name", "Variável", when=_is("type", "var")),
    F("choice", "var_op", "", options=COMPARE, when=_is("type", "var")),
    F("line", "var_value", "Valor", when=_is("type", "var")),
]

EVENTS = [("macro_stopped", "O macro terminar"), ("macro_started", "O macro começar"),
          ("macro_stopped_by_cond", "O macro parar por uma condição"), ("hotstring_fired", "Um atalho de texto for usado")]

MONITOR_FIELDS = [
    F("line", "name", "Nome do aviso"),
    F("segment", "trigger_type", "Avisar quando", options=[("image", "Imagem"), ("text", "Texto"),
                                                           ("pixel", "Cor"), ("event", "Evento")]),
    F("image", "image_data", "Imagem que vai aparecer", when=_is("trigger_type", "image")),
    F("line", "text_to_find", "Texto que vai aparecer", "Precisa do Tesseract OCR instalado.",
      when=_is("trigger_type", "text")),
    F("segment", "text_match_mode", "Como procurar", options=MATCH_MODES, when=_is("trigger_type", "text")),
    F("choice", "text_lang", "Idioma do texto", options=LANGS, when=_is("trigger_type", "text")),
    F("pos", "x y", "Ponto", when=_is("trigger_type", "pixel")),
    F("color", "color_rgb", "Cor", with_pos=True, when=_is("trigger_type", "pixel")),
    F("choice", "event_name", "", options=EVENTS, when=_is("trigger_type", "event")),
    F("hwnd", "target_hwnd target_win_name", "Olhar só dentro da janela", "Vazio: olha a tela inteira.",
      when=_is("trigger_type", "image", "text")),
    F("bool", "notify_phone", "Avisar no celular"),
    F("bool", "notify_pc", "Avisar no computador"),
    F("long", "custom_message", "Mensagem", "Vazio: usa o nome do aviso.", extra=True),
    F("bool", "attach_screenshot", "Enviar uma foto da tela junto",
      "A tela inteira passa pelos servidores do ntfy.sh.", extra=True),
    F("int", "cooldown_s", "Esperar entre avisos", high=3600, unit="segundos", extra=True),
    F("percent", "image_threshold", "Semelhança mínima", low=50, high=100, unit="%", extra=True,
      when=_is("trigger_type", "image")),
    F("int", "color_tolerance", "Tolerância da cor", high=255, extra=True, when=_is("trigger_type", "pixel")),
    F("bool", "text_case_sensitive", "Diferenciar maiúsculas", extra=True, when=_is("trigger_type", "text")),
    F("int", "text_min_confidence", "Certeza mínima da leitura", high=100, unit="%", extra=True,
      when=_is("trigger_type", "text")),
]


# ─────────────────────────────────────────────────────────────
# Regras
# ─────────────────────────────────────────────────────────────
def _defaults(cls) -> Values:
    blank = cls(action="") if cls is MacroStep else cls()
    return {f.name: copy.copy(getattr(blank, f.name)) for f in dataclass_fields(cls)}


def start_values(schema: list[Field], cls, item=None) -> Values:
    """Valores iniciais do painel: os do item existente ou os sugeridos."""
    if item is not None:
        return {name: copy.copy(getattr(item, name)) for f in schema for name in f.names}
    base = _defaults(cls)
    values = {name: base[name] for f in schema for name in f.names}
    for f in schema:
        if f.default is not None:
            values[f.names[0]] = copy.copy(f.default)
    for f in schema:   # escolha que não existe entre as opções vai para a primeira
        fix_choice(f, values)
    return values


def fix_choice(f: Field, values: Values) -> None:
    if f.options and f.visible(values) and values[f.names[0]] not in [key for key, _text in f.options]:
        values[f.names[0]] = f.options[0][0]


def _number(value: object, kind: type, fallback: float) -> float:
    try:
        return kind(str(value).replace(",", ".")) if str(value).strip() else fallback
    except ValueError:
        return fallback


def _clean_one(f: Field, values: Values, base: Values) -> Values:
    name = f.names[0]
    value = values.get(name)
    if f.kind in ("int", "float"):
        kind = int if f.kind == "int" else float
        number = _number(value, kind, base[name])
        return {name: kind(max(f.low, min(f.high, number)))}
    if f.kind == "percent":
        return {name: max(f.low, min(f.high, _number(value, float, base[name]) * 100)) / 100}
    if f.kind in ("pos", "region"):
        result: Values = {}
        for key in f.names:
            blank = None if base[key] is None else 0
            number = _number("" if values.get(key) is None else values[key], int, blank)
            result[key] = max(0, number) if key.startswith("ocr") else number
        return result
    if f.kind == "color":
        return {name: [int(max(0, min(255, _number(c, int, 0)))) for c in value] if value else None}
    if f.kind == "bool":
        return {name: bool(value)}
    if f.kind == "line" and name not in ("var_value", "cond_value", "text_to_find", "ocr_whitelist", "http_auth_value"):
        return {name: str(value or "").strip()}
    if f.kind in ("window", "key"):
        return {name: str(value or "").strip()}
    return {key: values.get(key) if values.get(key) is not None else base[key] for key in f.names}


def clean(schema: list[Field], cls, values: Values) -> Values:
    """Aplica limites e devolve ao padrão o que está escondido."""
    base = _defaults(cls)
    result = {name: base[name] for f in schema for name in f.names}
    for f in schema:
        if f.visible(values):
            result.update(_clean_one(f, values, base))
    return result


def build_step(action: str, values: Values, original: MacroStep | None = None) -> MacroStep:
    """Monta o passo. Editando, mantém o que o painel não mostra (posição na janela, por exemplo)."""
    cleaned = clean(STEP_FIELDS[action], MacroStep, values)
    if original is None or original.action != action:
        return MacroStep(action, **cleaned)
    step = copy.deepcopy(original)
    for a, b, rel_a, rel_b in (("x", "y", "rel_x", "rel_y"), ("x2", "y2", "rel_x2", "rel_y2")):
        if a in cleaned and (cleaned[a], cleaned[b]) != (getattr(step, a), getattr(step, b)):
            setattr(step, rel_a, None)
            setattr(step, rel_b, None)
    for name, value in cleaned.items():
        setattr(step, name, value)
    return step


def problem(action: str, step: MacroStep) -> str:
    """O que impede o passo de funcionar, em uma frase; vazio se estiver certo."""
    needs_image = action in ("wait_image", "image_click") or (action == "if" and step.cond_type == "image")
    if needs_image and not step.image_data:
        return "Falta escolher a imagem."
    if action == "move" and None in (step.x, step.y):
        return "Falta marcar o ponto da tela."
    if action == "drag" and None in (step.x, step.y, step.x2, step.y2):
        return "Falta marcar o início e o fim."
    if action in ("wait_pixel", "pixel_check") or (action == "if" and step.cond_type == "pixel"):
        if None in (step.x, step.y, step.color_rgb):
            return "Falta marcar o ponto e a cor."
    if action in ("ocr_read", "fishing_pd_track") and not (step.ocr_w and step.ocr_h):
        return "Falta selecionar a região da tela."
    if action == "click_text" and step.text_use_region and not (step.ocr_w and step.ocr_h):
        return "Falta selecionar a região da tela."
    if action == "wait" and step.delay_ms_max and step.delay_ms_max < step.delay_ms_min:
        return "O máximo precisa ser maior que o mínimo."
    if action == "wait" and step.delay_ms_min and not step.delay_ms_max:
        return "Falta o tempo máximo do sorteio."
    if action == "scroll" and not step.scroll_dy:
        return "Escolha quanto rolar: positivo sobe, negativo desce."
    required = {"key_press": ("key", "a tecla"), "key_down": ("key", "a tecla"), "key_up": ("key", "a tecla"),
                "click_text": ("text_to_find", "o texto a procurar"), "wait_window": ("window_title", "o título"),
                "http_request": ("http_url", "o endereço"), "open_target": ("target_id", "o destino"),
                "set_var": ("var_name", "o nome da variável"), "clipboard_get": ("var_name", "o nome da variável"),
                "ocr_read": ("ocr_var", "o nome da variável"), "call_macro": ("call_target", "o macro")}
    name, text = required.get(action, ("", ""))
    return f"Falta informar {text}." if name and not getattr(step, name) else ""


def stop_problem(sc: StopCondition) -> str:
    if sc.type == "image" and not sc.image_data:
        return "Falta escolher a imagem."
    if sc.type == "pixel" and None in (sc.x, sc.y, sc.color_rgb):
        return "Falta marcar o ponto e a cor."
    if sc.type == "var" and not sc.var_name:
        return "Falta informar o nome da variável."
    return ""


def monitor_problem(mon) -> str:
    if mon.trigger_type == "image" and not mon.image_data:
        return "Falta escolher a imagem."
    if mon.trigger_type == "text" and not mon.text_to_find:
        return "Falta informar o texto."
    if mon.trigger_type == "pixel" and None in (mon.x, mon.y, mon.color_rgb):
        return "Falta marcar o ponto e a cor."
    if not (mon.notify_phone or mon.notify_pc):
        return "Escolha onde avisar: celular ou computador."
    return ""


# ─────────────────────────────────────────────────────────────
# Resumos em português
# ─────────────────────────────────────────────────────────────
def seconds(ms: float) -> str:
    """1500 → "1,5 segundo"."""
    if ms < 100:
        return f"{int(ms)} ms"
    value = f"{ms / 1000:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{value} segundo" + ("s" if ms >= 2000 else "")


def _short(text: str | None, size: int = 60) -> str:
    text = " ".join((text or "").split())
    return text[:size] + "…" if len(text) > size else text


def _at(x, y, prefix: str = "em") -> list[tuple[str, bool]]:
    return [("onde o mouse estiver", False)] if x is None else [(prefix, False), (f"{x}, {y}", True)]


def _option(options: list[tuple[str, str]], key: str) -> str:
    return dict(options).get(key, key).lower()


def summary(step: MacroStep, target_name: Callable[[str], str] = lambda tid: tid) -> list[tuple[str, bool]]:
    """Descrição do passo em pedaços (texto, destaque)."""
    a, spec = step.action, ACTIONS.get(step.action)
    name = [(spec.label if spec else a, False)]
    if a in ("click", "double_click"):
        side = [] if step.button == "left" else [(f"com o botão {_option(BUTTONS, step.button)}", False)]
        return name + _at(step.x, step.y) + side
    if a == "right_click":
        return name + _at(step.x, step.y)
    if a == "move":
        return name + _at(step.x if step.x is not None else "?", step.y if step.y is not None else "?", "para")
    if a == "mouse_down":
        return [(f"Segurar o botão {_option(BUTTONS, step.button)}", False)] + (_at(step.x, step.y) if step.x is not None else [])
    if a == "mouse_up":
        return [(f"Soltar o botão {_option(BUTTONS, step.button)}", False)]
    if a == "drag":
        return [("Arrastar de", False), (f"{step.x}, {step.y}", True), ("até", False), (f"{step.x2}, {step.y2}", True)]
    if a == "scroll":
        return [("Rolar para", False), ("cima" if step.scroll_dy > 0 else "baixo", True), (f"{abs(step.scroll_dy)} vezes", False)]
    if a == "type":
        return [("Digitar", False), (f"“{_short(step.text)}”", True)]
    if a in ("key_press", "key_down", "key_up"):
        verb = {"key_press": "Apertar", "key_down": "Segurar", "key_up": "Soltar"}[a]
        return [(verb, False), ((step.key or "?").upper(), True)]
    if a == "wait":
        if step.delay_ms_max > 0 and step.delay_ms_max >= step.delay_ms_min:
            return [("Esperar entre", False), (seconds(step.delay_ms_min), True), ("e", False), (seconds(step.delay_ms_max), True)]
        return [("Esperar", False), (seconds(step.delay_ms), True)]
    if a == "wait_image":
        return [("Esperar a", False), ("imagem", True), (_option(APPEAR, step.image_wait_for), False)]
    if a == "wait_pixel":
        return [("Esperar a cor", False), (_hex(step.color_rgb), True), (_option(APPEAR, step.image_wait_for), False)] + _at(step.x, step.y)
    if a == "wait_window":
        return [("Esperar a janela", False), (_short(step.window_title), True)]
    if a == "image_click":
        return [("Clicar na", False), ("imagem", True)]
    if a == "click_text":
        return [("Clicar no texto", False), (f"“{_short(step.text_to_find)}”", True)]
    if a == "pixel_check":
        verb = "for" if step.color_condition == "match" else "não for"
        return [("Se a cor em", False), (f"{step.x}, {step.y}", True), (verb, False), (_hex(step.color_rgb), True),
                (f"pular {step.skip_steps}", False)]
    if a == "ocr_read":
        return [("Ler o texto da tela e guardar em", False), (step.ocr_var or "?", True)]
    if a == "if":
        if step.cond_type == "image":
            return [("Se a", False), ("imagem", True),
                    ("estiver na tela" if step.cond_op == "present" else "não estiver na tela", False)]
        if step.cond_type == "pixel":
            return [("Se a cor em", False), (f"{step.x}, {step.y}", True),
                    ("for" if step.cond_op == "match" else "não for", False), (_hex(step.color_rgb), True)]
        return [("Se", False), (step.var_name or "?", True), (_option(COMPARE, step.cond_op), False), (step.cond_value, True)]
    if a == "call_macro":
        slot = step.call_target_kind == "slot"
        return [("Rodar", False), (f"o perfil {step.call_target}" if slot else os.path.basename(step.call_target), True)]
    if a == "set_var":
        if step.var_op == "from_clipboard":
            return [("Guardar o que foi copiado em", False), (step.var_name, True)]
        if step.var_op == "to_clipboard":
            return [("Copiar", False), (_short(step.var_value), True)]
        return [("Em", False), (step.var_name or "?", True), (_option(VAR_OPS, step.var_op), False), (_short(step.var_value), True)]
    if a == "clipboard_set":
        return [("Copiar", False), (f"“{_short(step.var_value)}”", True)]
    if a == "clipboard_get":
        return [("Guardar o que foi copiado em", False), (step.var_name or "?", True)]
    if a == "http_request":
        return [(f"Chamar ({step.http_method})", False), (_short(step.http_url), True)]
    if a == "open_target":
        return [("Abrir", False), (target_name(step.target_id) or "?", True)]
    if a == "note":
        return [(_short(step.text, 90) or "Anotação", False)]
    return name


def side_note(step: MacroStep) -> str:
    """Informação discreta à direita: limite de tempo, repetições e espera."""
    parts = []
    if step.action in ("wait_image", "wait_pixel", "image_click"):
        parts.append(f"até {seconds(step.image_timeout_ms)}")
    if step.action == "wait_window":
        parts.append(f"até {seconds(step.window_timeout_ms)}")
    if step.repeat > 1:
        parts.append(f"{step.repeat}×")
    if step.delay_ms and step.action != "wait":
        parts.append(f"após {seconds(step.delay_ms)}")
    return " · ".join(parts)


def stop_summary(sc: StopCondition) -> str:
    if sc.type == "image":
        return "Quando a imagem aparecer na tela"
    if sc.type == "pixel":
        return f"Quando a cor em {sc.x}, {sc.y} for {_hex(sc.color_rgb)}"
    return f"Quando {sc.var_name} {_option(COMPARE, sc.var_op)} {sc.var_value}"


def _hex(rgb: list | None) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb) if rgb else "?"
