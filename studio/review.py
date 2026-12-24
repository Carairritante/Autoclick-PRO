"""Confere o macro antes de executar: o que falta, o que sumiu e teclas em conflito. Sem Qt."""
from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass

from core.engine import _parse_type_tokens
from core.macro_schema import MacroStep, StopCondition, load_script, macrostep_from_dict
from studio.hotkeys import parts
from studio.schema import problem, stop_problem


@dataclass(frozen=True)
class Issue:
    text: str
    step: int = -1         # passo com o problema; -1 quando não é de um passo
    reader: bool = False   # falta baixar a leitura de tela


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


def step_problems(steps: list[MacroStep]) -> dict[int, str]:
    """O que impede cada passo de funcionar, em poucas palavras."""
    found = {}
    for index, step in enumerate(steps):
        why = problem(step.action, step)
        if why:
            found[index] = why[0].lower() + why[1:].rstrip(".")
    return found | block_problems(steps)


def _keys_pressed(step: MacroStep) -> list[str]:
    if step.action in ("key_press", "key_down"):
        return [step.key or ""]
    if step.action == "type":
        return [value for kind, value in _parse_type_tokens(step.text or "") if kind == "key"]
    return []


def _fires(pressed: str, hotkey: str, always: bool) -> bool:
    """Apertar `pressed` dispara `hotkey`? Mesma regra de Hotkeys._fire."""
    if not pressed or not hotkey:
        return False
    held, last = parts(pressed)
    modifiers, key = parts(hotkey)
    if key == last:
        return modifiers <= held and (always or not held - modifiers - {"shift"})
    return key in held and not modifiers


def _missing(app, step: MacroStep) -> str:
    """O que o passo usa e não existe mais neste computador."""
    if step.action == "open_target" and step.target_id and not app.targets.get_by_id(step.target_id):
        return "o destino foi removido"
    if step.action == "call_macro" and step.call_target:
        slot = step.call_target_kind == "slot"
        name = f"o perfil {step.call_target}" if slot else f"o arquivo {os.path.basename(step.call_target)}"
        try:
            called = load_script(app.slot_path(step.call_target) if slot else step.call_target)
        except (OSError, TypeError, ValueError, AttributeError):
            return f"{name} não foi encontrado" if not slot else f"{name} está vazio"
        if not called.macro_steps:
            return f"{name} não tem passos"
    return ""


def screen_uses(app, steps: list[MacroStep], stops: list[StopCondition], seen: tuple[str, ...] = ()) -> set[str]:
    """O que o macro faz com a tela, contando os macros que ele chama: "image", "text", os dois ou nada."""
    uses = {"image" for stop in stops if stop.enabled and stop.type == "image"}
    for step in steps:
        if step.action in ("image_click", "wait_image") or (step.action == "if" and step.cond_type == "image"):
            uses.add("image")
        elif step.action in ("click_text", "ocr_read"):
            uses.add("text")
        elif step.action == "call_macro" and step.call_target:
            path = app.slot_path(step.call_target) if step.call_target_kind == "slot" else step.call_target
            if path not in seen:
                try:
                    called = load_script(path)
                except (OSError, TypeError, ValueError, AttributeError):
                    continue        # _missing já avisa
                uses |= screen_uses(app, [macrostep_from_dict(d) for d in called.macro_steps], [], (*seen, path))
    return uses


def missing_uses(driver, uses: set[str]) -> set[str]:
    """Das leituras em `uses`, as que este computador ainda não consegue fazer."""
    ready = {"image": driver.has_opencv, "text": driver.has_tesseract}
    return {use for use in uses if not ready[use]()}


def review(app) -> Iterator[Issue]:
    """Avisos sobre o macro aberto em `app` (Controller), na ordem dos passos."""
    from studio.controller import HOTKEYS
    problems = step_problems(app.steps)
    keys = [(name, text, getattr(app.prefs, name)) for name, text in HOTKEYS]
    for index, step in enumerate(app.steps):
        why = problems.get(index) or _missing(app, step)
        if why:
            yield Issue(f"Passo {index + 1}: {why}.", index)
        for name, text, hotkey in keys:
            if any(_fires(pressed, hotkey, name == "hk_stop") for pressed in _keys_pressed(step)):
                yield Issue(f"Passo {index + 1}: aperta {hotkey.upper()}, que também é a tecla de “{text}” deste app.",
                            index)
    for stop in app.stops:
        why = stop_problem(stop) if stop.enabled else ""
        if why:
            yield Issue(f"Parar sozinho, “{stop.label or 'Sem nome'}”: {why[0].lower()}{why[1:]}")
    for i, (_name, text, hotkey) in enumerate(keys):
        for _other, other_text, other_key in keys[i + 1:]:
            if hotkey and hotkey == other_key:
                yield Issue(f"A tecla {hotkey.upper()} serve para “{text}” e para “{other_text}”.")
    missing = missing_uses(app.driver, screen_uses(app, app.steps, app.stops))
    if missing:
        names = " e ".join(name for use, name in (("image", "o OpenCV"), ("text", "o Tesseract")) if use in missing)
        yield Issue(f"Falta instalar a leitura de tela ({names}).", reader=True)
