"""
ui/templates.py — Biblioteca de templates prontos + helper de aplicação.

Templates cobrem 4 tipos: autoclick, autokey, macro, hotstring. Cada um
configura a feature relevante via `var_*` ou objetos do schema. O usuário
escolhe na galeria (ui/template_gallery.py) e o app aplica via
`apply_template(app, tpl)`.

Adicionar template novo: anexar dict na lista TEMPLATES abaixo.
"""
from __future__ import annotations

from dataclasses import dataclass, field


# ─── Categorias ──────────────────────────────────────────────────────
CAT_GAMES   = "🎮 Jogos"
CAT_WORK    = "💼 Trabalho"
CAT_ACCESS  = "♿ Acessibilidade"
CAT_INTEG   = "🔌 Integrações"
CAT_HS      = "✨ Hotstrings"
# Ordem em que aparecem no notebook
CATEGORIES_ORDER = [CAT_GAMES, CAT_WORK, CAT_ACCESS, CAT_INTEG, CAT_HS]


@dataclass
class Template:
    id: str                           # slug único, ex: "afk_clicker_2s"
    name: str                         # "AFK Clicker 2s"
    category: str                     # ver CAT_* acima
    icon: str                         # emoji exibido no card (renderizado grande)
    description: str                  # 1-2 frases curtas
    type: str                         # "autoclick" | "autokey" | "macro" | "hotstring"
    config: dict = field(default_factory=dict)
    warning: str = ""                 # opcional, ex: "Use com cuidado em jogos online"


# ─── Catálogo de templates ───────────────────────────────────────────
TEMPLATES: list[Template] = [
    # ═══ JOGOS ═══════════════════════════════════════════════════
    Template(
        id="afk_clicker_2s",
        name="Clicar a cada 2 segundos",
        category=CAT_GAMES,
        icon="🐢",
        description="Clica sozinho a cada 2 segundos, para o jogo não desconectar você por inatividade.",
        type="autoclick",
        config={
            "var_mouse_btn": "left",
            "var_click_type": "single",
            "var_interval_h": "0", "var_interval_m": "0",
            "var_interval_s": "2", "var_interval_ms": "0",
            "var_pos_mode": "cursor",
            "var_rep_mode": "infinite",
            "var_burst": "1",
        },
    ),
    Template(
        id="spam_click_turbo",
        name="Cliques rápidos",
        category=CAT_GAMES,
        icon="⚡",
        description="20 cliques por segundo no lugar do mouse. Bom para jogos de clicar e coletar.",
        type="autoclick",
        warning="Jogos online com anti-cheat podem punir cliques automáticos.",
        config={
            "var_mouse_btn": "left",
            "var_click_type": "single",
            "var_interval_h": "0", "var_interval_m": "0",
            "var_interval_s": "0", "var_interval_ms": "50",
            "var_pos_mode": "cursor",
            "var_rep_mode": "infinite",
            "var_burst": "1",
        },
    ),
    Template(
        id="spam_chat_msg",
        name="Repetir mensagem no chat",
        category=CAT_GAMES,
        icon="💬",
        description="Envia a mesma mensagem 50 vezes, uma por segundo. Troque o texto e abra o chat antes.",
        type="autokey",
        config={
            "type_text": "Mensagem aqui",
            "var_type_paste": True,
            "var_type_enter": True,
            "var_type_interval": "1000",
            "var_type_interval_max": "",
            "var_type_rep_mode": "count",
            "var_type_rep_count": "50",
            "var_type_delay": "3",
        },
    ),
    Template(
        id="pesca_minecraft",
        name="Pesca no Minecraft",
        category=CAT_GAMES,
        icon="🎣",
        description="Clica com o botão direito a cada 5 segundos. Deixe o jogo na frente antes de começar.",
        type="macro",
        config={
            "macro_steps": [
                {"action": "click", "button": "right", "delay_ms": 0},
                {"action": "wait", "delay_ms": 5000},
            ],
            "macro_speed": "1",
            "rep_mode": "infinite",
        },
    ),
    Template(
        id="roblox_anti_afk",
        name="Ficar ativo no Roblox",
        category=CAT_GAMES,
        icon="🚀",
        description="Aperta espaço a cada 60 segundos, para o jogo não desconectar você por inatividade.",
        type="macro",
        config={
            "macro_steps": [
                {"action": "key_press", "key": "space", "delay_ms": 0},
                {"action": "wait", "delay_ms": 60000},
            ],
            "macro_speed": "1",
            "rep_mode": "infinite",
        },
    ),
    Template(
        id="gpo_fishing_auto_tap",
        name="Pesca no Grand Piece Online",
        category=CAT_GAMES,
        icon="🎣",
        description="Segura e solta o mouse para manter o peixe branco junto da barra cinza do medidor.",
        type="macro",
        warning=(
            "Antes de usar:\n1. Lance a vara e espere a mordida, para o medidor aparecer.\n2. Dê dois "
            "cliques no passo de pesca e use “Selecionar na tela” em volta do medidor inteiro.\n3. As "
            "três cores já são as do jogo: guia azul, peixe branco e barra cinza. Mude só se as suas "
            "forem diferentes.\n\nVocê lança a vara; o macro cuida do medidor e espera a próxima.\n\n"
            "Macros vão contra as regras do Roblox: use por sua conta e risco."
        ),
        config={
            "macro_steps": [
                # ── PD tracking do minigame de pesca ─────────────
                # Regiao default: vai precisar ajustar via 'Selecionar Regiao'
                # Defaults GPO: coluna azul + peixe branco + barra cinza
                {"action": "fishing_pd_track",
                 "x": 1700, "y": 300,
                 "ocr_w": 50, "ocr_h": 400,
                 "color_rgb": [85, 170, 255],        # guia (coluna azul)
                 "fish_player_color": [255, 255, 255], # peixe (branco)
                 "fish_target_color": [25, 25, 25],   # alvo (cinza escuro)
                 "color_tolerance": 5,
                 "fish_kp": 0.3,
                 "fish_kd": 0.15,
                 "fish_pd_clamp": 1.0,
                 "fish_min_pixels": 3,
                 "fish_wall_ratio": 0.1,              # forca borda nos extremos (anti-perda)
                 "fish_fps": 30,
                 "button": "left",
                 "image_timeout_ms": 60000,           # 60s max por pescada
                 "delay_ms": 0},
                # Aguarda 3s entre pescadas (animacao de loot + recasting)
                {"action": "wait", "delay_ms": 3000},
            ],
            "macro_speed": "1",
            "rep_mode": "infinite",
        },
    ),
    Template(
        id="naramo_manutencao_usina",
        name="Naramo: teste de reparo E/Q",
        category=CAT_GAMES,
        icon="⚛",
        description="Aperta E ou Q quando a barra vermelha entra na zona azul. Você segura o botão do mouse.",
        type="macro",
        warning=(
            "Antes de usar, abra o minijogo uma vez e marque duas cores:\n1. No passo “Esperar a cor”, "
            "use “Marcar na tela” no centro da zona azul quando a barra vermelha passar por ali.\n2. No "
            "passo “Se a cor”, marque um ponto da letra Q que não exista no E, como o rabinho dela.\n\n"
            "Durante o minijogo, segure o botão esquerdo do mouse. O macro aperta a tecla certa."
        ),
        config={
            "macro_steps": [
                # ── 1. Timing: aguarda barra vermelha chegar no centro da zona azul ──
                # EDITE x/y pro centro real da zona azul (use F10 / 'Capturar Cor')
                # EDITE color_rgb pra cor da PONTA da barra vermelha
                {"action": "wait_pixel",
                 "x": 960, "y": 540,
                 "color_rgb": [220, 30, 30],
                 "color_tolerance": 35,
                 "image_timeout_ms": 4000,
                 "image_wait_for": "present",
                 "image_skip_steps": 6,  # se nao chegar em 4s, pula todo o bloco
                 "delay_ms": 0},
                # ── 2. Detecta letra: pixel DENTRO do glifo Q (ausente em E) ──────
                # EDITE x/y pra pixel caracteristico de Q (ex: rabinho inferior)
                # EDITE color_rgb pra cor da letra renderizada (geralmente branca)
                {"action": "if",
                 "cond_type": "pixel",
                 "x": 960, "y": 480,
                 "color_rgb": [255, 255, 255],
                 "color_tolerance": 30,
                 "cond_op": "match",
                 "delay_ms": 0},
                # 3. Pixel branco encontrado → e a letra Q
                {"action": "key_press", "key": "q", "delay_ms": 0},
                {"action": "else"},
                # 4. Pixel ausente → e a letra E
                {"action": "key_press", "key": "e", "delay_ms": 0},
                {"action": "endif"},
                # ── 5. Anti-spam: nao deixa pressionar 2x na mesma zona ──────────
                {"action": "wait", "delay_ms": 100},
            ],
            "macro_speed": "1",
            "rep_mode": "infinite",
        },
    ),
    Template(
        id="naramo_reator_estabilizar",
        name="Naramo: ficar ativo no plantão",
        category=CAT_GAMES,
        icon="🔧",
        description="Anda um pouco para os lados a cada 4 minutos, para o jogo não desconectar você por inatividade.",
        type="macro",
        warning="Só evita a inatividade: não controla o reator.",
        config={
            "macro_steps": [
                # ── Movimenta personagem brevemente (2 passos pra cada lado) ──
                {"action": "key_press", "key": "d", "delay_ms": 0},
                {"action": "wait", "delay_ms": 200},
                {"action": "key_press", "key": "a", "delay_ms": 0},
                # ── Aguarda 4 minutos antes do proximo movimento ──
                {"action": "wait", "delay_ms": 240000},
            ],
            "macro_speed": "1",
            "rep_mode": "infinite",
        },
    ),

    # ═══ TRABALHO ════════════════════════════════════════════════
    Template(
        id="hs_email",
        name="E-mail",
        category=CAT_WORK,
        icon="📧",
        description="Digite :em: em qualquer programa e ele vira o seu e-mail. Troque o texto pelo seu.",
        type="hotstring",
        config={
            "trigger": ":em:",
            "expand": "seu@email.com",
            "enabled": True,
            "force_type": False,
        },
    ),
    Template(
        id="hs_assinatura",
        name="Assinatura de e-mail",
        category=CAT_WORK,
        icon="✍",
        description="Digite :sig: e ele vira a sua assinatura completa. Troque o texto pela sua.",
        type="hotstring",
        config={
            "trigger": ":sig:",
            "expand": "Atenciosamente,\nSeu Nome\n📧 seu@email.com\n📱 (11) 99999-9999",
            "enabled": True,
            "force_type": False,
        },
    ),
    Template(
        id="hs_pix",
        name="Chave PIX",
        category=CAT_WORK,
        icon="💰",
        description="Digite :pix: e ele vira a sua chave PIX. Troque o texto pela sua.",
        type="hotstring",
        config={
            "trigger": ":pix:",
            "expand": "Chave PIX: seuemail@gmail.com\nNome: Seu Nome Completo",
            "enabled": True,
            "force_type": False,
        },
    ),
    Template(
        id="hs_obg",
        name="Agradecimento",
        category=CAT_WORK,
        icon="🙏",
        description="Digite :obg: e ele vira uma resposta de agradecimento.",
        type="hotstring",
        config={
            "trigger": ":obg:",
            "expand": "Muito obrigado pela atenção! Aguardo seu retorno.",
            "enabled": True,
            "force_type": False,
        },
    ),
    Template(
        id="form_tab_type",
        name="Preencher formulário",
        category=CAT_WORK,
        icon="📋",
        description="Preenche três campos, passando de um para o outro com Tab. Troque os textos pelos seus.",
        type="macro",
        config={
            "macro_steps": [
                {"action": "type", "text": "Nome Completo", "delay_ms": 0},
                {"action": "key_press", "key": "tab", "delay_ms": 100},
                {"action": "type", "text": "email@exemplo.com", "delay_ms": 0},
                {"action": "key_press", "key": "tab", "delay_ms": 100},
                {"action": "type", "text": "Mensagem do formulário aqui", "delay_ms": 0},
            ],
            "macro_speed": "1",
            "rep_mode": "count",
            "rep_count": "1",
        },
    ),

    # ═══ ACESSIBILIDADE ══════════════════════════════════════════
    Template(
        id="refresh_f5",
        name="Atualizar a página",
        category=CAT_ACCESS,
        icon="🔄",
        description="Aperta F5 a cada 30 segundos. Deixe a página na frente.",
        type="autokey",
        config={
            "type_text": "{F5}",
            "var_type_paste": False,
            "var_type_enter": False,
            "var_type_interval": "30000",
            "var_type_interval_max": "",
            "var_type_rep_mode": "infinite",
            "var_type_rep_count": "10",
            "var_type_delay": "3",
        },
    ),
    Template(
        id="keep_alive_space",
        name="Manter o computador ativo",
        category=CAT_ACCESS,
        icon="🚦",
        description="Aperta espaço a cada 5 minutos no programa que estiver na frente.",
        type="autokey",
        config={
            "type_text": "{SPACE}",
            "var_type_paste": False,
            "var_type_enter": False,
            "var_type_interval": "300000",
            "var_type_interval_max": "",
            "var_type_rep_mode": "infinite",
            "var_type_rep_count": "10",
            "var_type_delay": "3",
        },
    ),
    Template(
        id="scroll_loop",
        name="Rolar a página sozinho",
        category=CAT_ACCESS,
        icon="📜",
        description="Desce a página aos poucos, para ler textos longos sem usar as mãos.",
        type="macro",
        config={
            "macro_steps": [
                # Scroll suave: quebra 1 unidade de wheel em 6 micro-scrolls com
                # 30ms entre eles — sensação de rolagem contínua.
                {"action": "scroll", "scroll_dy": -1, "scroll_smooth": True,
                 "delay_ms": 0},
                {"action": "wait", "delay_ms": 1200},
            ],
            "macro_speed": "1",
            "rep_mode": "infinite",
        },
    ),

    # ═══ INTEGRAÇÕES (usam o step http_request) ══════════════════
    Template(
        id="discord_webhook_notify",
        name="Avisar no Discord",
        category=CAT_INTEG,
        icon="💬",
        description="Envia uma mensagem para um canal do Discord por um webhook seu.",
        type="macro",
        warning="Cole o endereço do seu webhook no passo. No Discord: Configurações do canal, Integrações, Webhooks.",
        config={
            "macro_steps": [
                {"action": "http_request",
                 "http_url": "https://discord.com/api/webhooks/SEU/WEBHOOK_AQUI",
                 "http_method": "POST",
                 "http_body": '{"content": "Olá do AutoClick Pro! 🤖"}',
                 "delay_ms": 0},
            ],
            "macro_speed": "1",
            "rep_mode": "count",
            "rep_count": "1",
        },
    ),
    Template(
        id="telegram_bot_notify",
        name="Avisar no Telegram",
        category=CAT_INTEG,
        icon="✈",
        description="Envia uma mensagem pelo seu bot do Telegram. Crie o bot conversando com @BotFather.",
        type="macro",
        warning="Troque BOT_TOKEN no endereço e CHAT_ID no conteúdo do passo pelos seus.",
        config={
            "macro_steps": [
                {"action": "http_request",
                 "http_url": "https://api.telegram.org/botBOT_TOKEN/sendMessage",
                 "http_method": "POST",
                 "http_body": '{"chat_id": "CHAT_ID", "text": "Olá do AutoClick Pro!"}',
                 "delay_ms": 0},
            ],
            "macro_speed": "1",
            "rep_mode": "count",
            "rep_count": "1",
        },
    ),
    Template(
        id="alert_when_text_appears",
        name="Avisar quando um texto aparecer",
        category=CAT_INTEG,
        icon="🚨",
        description="Procura “GAME OVER” na tela. Quando aparece, clica nele e avisa no Discord.",
        type="macro",
        warning="Troque o texto procurado e o endereço do webhook. Precisa do Tesseract OCR instalado.",
        config={
            "macro_steps": [
                {"action": "click_text",
                 "text_to_find": "GAME OVER",
                 "text_match_mode": "contains",
                 "text_use_region": False,
                 "text_skip_steps": 1,
                 "delay_ms": 0},
                {"action": "http_request",
                 "http_url": "https://discord.com/api/webhooks/SEU/WEBHOOK",
                 "http_method": "POST",
                 "http_body": '{"content": "🚨 Texto detectado na tela!"}',
                 "delay_ms": 0},
                {"action": "wait", "delay_ms": 2000},
            ],
            "macro_speed": "1",
            "rep_mode": "infinite",
        },
    ),

    # ═══ HOTSTRINGS RÁPIDAS ══════════════════════════════════════
    Template(
        id="hs_oi",
        name="Saudação rápida",
        category=CAT_HS,
        icon="👋",
        description="Digite :oi: e ele vira “Olá! Tudo bem?”.",
        type="hotstring",
        config={
            "trigger": ":oi:",
            "expand": "Olá! Tudo bem?",
            "enabled": True,
            "force_type": False,
        },
    ),
    Template(
        id="hs_lorem",
        name="Texto de exemplo",
        category=CAT_HS,
        icon="📝",
        description="Digite :loren: e ele vira um Lorem Ipsum, para testar a aparência de páginas.",
        type="hotstring",
        config={
            "trigger": ":loren:",
            "expand": ("Lorem ipsum dolor sit amet, consectetur adipiscing elit. "
                       "Sed do eiusmod tempor incididunt ut labore et dolore magna "
                       "aliqua ut enim ad minim veniam quis nostrud exercitation."),
            "enabled": True,
            "force_type": False,
        },
    ),
    Template(
        id="hs_horario",
        name="Horário comercial",
        category=CAT_HS,
        icon="🕐",
        description="Digite :horario: e ele vira “Segunda a sexta, 9h às 18h. Sábado 9h às 13h.”",
        type="hotstring",
        config={
            "trigger": ":horario:",
            "expand": "Segunda a sexta, 9h às 18h. Sábado 9h às 13h.",
            "enabled": True,
            "force_type": False,
        },
    ),
    Template(
        id="hs_meet_link",
        name="Link do Google Meet",
        category=CAT_HS,
        icon="🎥",
        description="Digite :meet: e ele vira o seu link do Meet. Troque o texto pelo seu.",
        type="hotstring",
        config={
            "trigger": ":meet:",
            "expand": "https://meet.google.com/seu-link-aqui",
            "enabled": True,
            "force_type": False,
        },
    ),
    Template(
        id="hs_zoom_link",
        name="Link do Zoom",
        category=CAT_HS,
        icon="📹",
        description="Digite :zoom: e ele vira o seu link do Zoom. Troque o texto pelo seu.",
        type="hotstring",
        config={
            "trigger": ":zoom:",
            "expand": "https://zoom.us/j/seu-link-aqui",
            "enabled": True,
            "force_type": False,
        },
    ),
]


def templates_by_category() -> dict[str, list[Template]]:
    """Agrupa TEMPLATES por categoria, na ordem de CATEGORIES_ORDER."""
    out: dict[str, list[Template]] = {cat: [] for cat in CATEGORIES_ORDER}
    for t in TEMPLATES:
        out.setdefault(t.category, []).append(t)
    return out


def apply_template(app, tpl: Template) -> bool:
    """Aplica template no app. Retorna True se aplicou, False se cancelado.

    - autoclick/autokey: seta as var_* relevantes e troca pra aba certa
    - macro: confirma se já tem steps, depois aplica MacroScript
    - hotstring: bloqueia duplicatas; adiciona à lista e salva
    """
    from tkinter import messagebox

    if tpl.type == "autoclick":
        _set_vars(app, tpl.config)
        app._nb.select(app.tab_click)
        app._set_status(f"📚 Template carregado: {tpl.name}", toast=True)
        return True

    if tpl.type == "autokey":
        if "type_text" in tpl.config:
            app.type_text.delete("1.0", "end")
            app.type_text.insert("1.0", tpl.config["type_text"])
        rest = {k: v for k, v in tpl.config.items() if k != "type_text"}
        _set_vars(app, rest)
        app._nb.select(app.tab_key)
        app._set_status(f"📚 Template carregado: {tpl.name}", toast=True)
        return True

    if tpl.type == "macro":
        if app._macro_steps:
            if not messagebox.askyesno(
                "Substituir macro atual?",
                f"Vai substituir os {len(app._macro_steps)} step(s) atuais "
                f"por '{tpl.name}'.\n\nContinuar?",
                parent=app,
            ):
                return False
        from core.macro_schema import MacroScript
        config = dict(tpl.config)
        # Nos templates de macro, rep_* é a repetição do macro, não a do clicker
        config["macro_rep_mode"] = config.pop("rep_mode", "infinite")
        config["macro_rep_count"] = config.pop("rep_count", "1")
        script = MacroScript(**config)
        app._apply_script(script)
        app._nb.select(app.tab_macro)
        app._set_status(f"📚 Template carregado: {tpl.name}", toast=True)
        return True

    if tpl.type == "hotstring":
        items = app._hotstrings.get_all()
        if any(h.get("trigger") == tpl.config.get("trigger") for h in items):
            messagebox.showinfo(
                "Hotstring já existe",
                f"O trigger '{tpl.config.get('trigger')}' já existe nas suas hotstrings.",
                parent=app,
            )
            return False
        items.append(dict(tpl.config))
        app._hotstrings.set_all(items)
        app._save_hotstrings()
        app._refresh_hs_tree()
        app._nb.select(app.tab_hs)
        app._set_status(f"📚 Hotstring '{tpl.config.get('trigger')}' adicionada.", toast=True)
        return True

    return False


def _set_vars(app, config: dict) -> None:
    """Aplica config em var_* tk variables. Lida com Bool vs StringVar."""
    for var_name, val in config.items():
        try:
            var = getattr(app, var_name)
        except AttributeError:
            continue
        try:
            if isinstance(val, bool):
                var.set(val)  # BooleanVar
            else:
                var.set(str(val))  # StringVar
        except Exception:
            pass
