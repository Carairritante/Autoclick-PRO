# AutoClick Pro

Automatizador "faz tudo" pra Windows. Clica, digita, espera, decide, encadeia ações — tudo sem código, com gravador visual e editor de macros.

**Grátis. Sem login. Sem nuvem. Sem propaganda.**

| Modo escuro | Modo claro |
|---|---|
| ![Tela Clicar no modo escuro](docs/estudio-escuro.png) | ![Tela Macros no modo claro](docs/estudio-claro.png) |

---

## ✨ Features principais

- **🖱 AutoClick** — clicks automáticos em posição fixa, no cursor ou em sequência. Burst, humanização, jitter, "modo janela" (clica numa janela sem mover o cursor real).
- **⌨ AutoKeyboard** — digita texto repetidamente. Aceita Unicode (acentos, emoji), tokens (`{ENTER}`, `{F1}`), modo paste (Ctrl+V), intervalo aleatório.
- **🤖 Macro Editor** — sequência visual de ações. 22+ tipos de step:
  - Interação: `click`, `double_click`, `right_click`, `drag`, `move`, `scroll`
  - Teclado: `key_press`, `key_down`, `key_up`, `type`
  - Tempo: `wait`, `wait_window`
  - Visão: `pixel_check`, `image_click`, `wait_image`, `wait_pixel`, `click_text (OCR)`, `ocr_read`
  - Lógica: `if / else / endif`, `set_var`, `call_macro`
  - **🌐 `http_request`** — chama qualquer API REST (Discord webhook, Telegram bot, Home Assistant, etc.)
- **⏺ Gravador** — aperta F10, faz suas ações, F10 de novo. Vira macro editável.
- **✨ Hotstrings** — atalhos de texto que expandem em qualquer app (`:mail:` → seu email).
- **📅 Agendador** — execute macros em horários específicos, com recorrência diária/semanal.
- **📡 Monitoramento via Celular** — alertas e controle remoto via [ntfy.sh](https://ntfy.sh). Pareie via QR code e controle o PC do celular.
- **🎯 Stop Conditions** — para automaticamente se uma imagem aparece / pixel bate cor / variável atinge valor.
- **📚 Galeria de Exemplos** — templates prontos para jogos, trabalho, integrações e hotstrings.
- **💾 3 slots de perfis** + export/import JSON. O que está na tela é salvo sozinho e volta ao reabrir o app.
- **🌗 Interface Estúdio** com modo escuro e claro, animações, tray icon, fullscreen, hotkeys globais.

---

## 🌐 HTTP Request — Integre com qualquer serviço

O step `http_request` permite chamar qualquer API REST de dentro de um macro, sem código:

```
Discord webhook → POST {"content": "Farm terminou!"} → notificação no celular
Telegram bot    → POST sendMessage                    → alerta no grupo
Home Assistant  → POST services/light/turn_on         → apaga a luz do quarto
OBS WebSocket   → POST requests/StartRecord           → inicia gravação
```

**Modos:** Simples (URL + método + body) e Avançado (headers livres, autenticação Bearer/Basic, timeout, salvar resposta em variável).

Suporta interpolação de variáveis no URL, body e headers: `{"user": "{nome}", "score": "{pontos}"}`.

---

## 🎮 Funciona em jogos (incluindo Roblox)

Usa `SendInput` com scan codes — passa pelo Raw Input do Roblox e outros jogos AAA que filtram inputs sintéticos. Modo "janela alvo" permite clicar numa janela específica sem perder foco da janela ativa.

### ⏳ wait_pixel — Reações em tempo real (200Hz)

Novo step que monitora um pixel específico da tela a 200Hz e age no instante em que a cor mudar:

- **Minigames de skill-check** (barra deslizante, círculo retrátil): coloca o watcher no centro da zona alvo e dispara um `key_press` quando o cursor passa por ali.
- **Trigger por cor**: espera pixel ficar vermelho (cooldown encerrou) → dispara habilidade.
- **Absent mode**: espera a cor desaparecer → reage.

---

## 📥 Instalação (Windows)

### [⬇ Baixar o AutoClickPro-Setup.exe](https://github.com/Carairritante/Autoclick-PRO/releases/latest/download/AutoClickPro-Setup.exe)

Dê dois cliques no arquivo, escolha os atalhos e clique em **Instalar**. Não precisa de Python, de internet nem de administrador.

- **Macros que acham imagens ou leem textos (OCR)** precisam da leitura de tela (OpenCV e Tesseract), que é um download à parte. Marque a opção na instalação, ou deixe para depois: o app oferece quando um macro precisar, e também em **Ajustes → Leitura de tela**.
- **"O Windows protegeu o computador"?** O instalador ainda não tem assinatura digital. Clique em **Mais informações** → **Executar assim mesmo**.
- **Já usa o app?** Instale por cima, mesmo se a sua versão veio do `instalar.bat`. Seus perfis continuam.
- **Versões novas:** a partir da 2.10, o app avisa quando sai uma e instala com um clique, em **Atualizar**. Dá para desligar o aviso em **Ajustes → Sobre**.
- **Para desinstalar:** Configurações do Windows → Aplicativos. Ele pergunta se você quer manter os perfis.

Funciona no Windows 10 (1809 ou mais novo) e no Windows 11, de 64 bits. [Todas as versões](../../releases).

---

## ⌨ Hotkeys globais (padrão)

| Tecla | Ação |
|-------|------|
| `F6`  | Liga/desliga AutoClick, ou clica só enquanto você segura (em **Clicar até → Soltar a tecla**) |
| `F7`  | Liga/desliga AutoKeyboard |
| `F8`  | 🚨 Parada de emergência |
| `F9`  | Inicia/para o Macro |
| `F10` | Inicia/para a Gravação |
| `Pause/Break` | Pausa/Retoma o macro |

Reconfiguráveis em **Ajustes → Teclas**.

**Parada de emergência extra:** jogue o cursor pro canto superior esquerdo da tela rapidamente — para tudo instantaneamente.

---

## 📱 Controle remoto via celular (ntfy.sh)

1. Instale o app **ntfy** ([Play Store](https://play.google.com/store/apps/details?id=io.heckel.ntfy) / [App Store](https://apps.apple.com/us/app/ntfy/id1625396347)) — gratuito, open-source.
2. Na tela **Celular**, clique em **Conectar celular**. A conexão liga sozinha.
3. Abra o app ntfy → `+` → escanear QR.
4. Pronto. Mande comandos pelo app:

### Comandos de macro

| Comando | O que faz |
|---------|-----------|
| `/run` | Inicia macro atual |
| `/run 1` ou `/run nome` | Carrega slot e inicia |
| `/stop` | Para tudo |
| `/pause` / `/resume` | Pausa/retoma macro |
| `/status` | Recebe estado atual |
| `/screen` | Recebe screenshot da tela |
| `/help` | Lista comandos disponíveis |

### Comandos de sistema (opt-in na tela Celular)

| Comando | O que faz |
|---------|-----------|
| `/shutdown [N]` | Desliga o PC em N segundos (padrão: 30s) |
| `/abort` | Cancela shutdown agendado |
| `/sleep` | Suspende o PC |
| `/lock` | Bloqueia a tela |
| `/volume <0-100\|up\|down\|mute>` | Controla o volume |
| `/launch <app>` | Abre um app (chrome, discord, notepad, etc.) |
| `/window <nome>` | Traz janela pro foco |
| `/type <texto>` | Digita texto na janela ativa |
| `/click X Y` | Clica numa coordenada da tela |

> Comandos de sistema são **desativados por padrão** — marque explicitamente os que quiser permitir.

Você também pode criar **Monitores** que disparam notificações quando algo aparece na tela (ex: "Game Over detectado").

---

## 📚 Galeria de Exemplos

Templates prontos disponíveis em **Exemplos**:

| Categoria | Templates |
|-----------|-----------|
| 🎮 Jogos | AFK Clicker, Spam Click, Pesca Minecraft, Anti-AFK Roblox, **Pesca GPO**, **Naramo Manutenção Usina**, **Naramo Estabilizar Reator** |
| 🔌 Integrações | Notificar Discord (Webhook), Notificar Telegram (Bot), Alerta texto na tela → Discord |
| 💼 Trabalho | Email, Assinatura, Chave PIX, Preencher formulário |
| ♿ Acessibilidade | Auto-refresh F5, Manter ativo, Scroll automático |
| ✨ Hotstrings | Saudação, Lorem ipsum, Horário comercial, Google Meet, Zoom |

---

## 🔧 Pra desenvolvedores

Rodar do código fonte:

```bash
pip install -r requirements.txt
python AutoClickPro.py             # interface Estúdio
python AutoClickPro.py --classica  # interface antiga
```

Rodar os testes (não mexem no mouse nem nos seus perfis):

```bash
pip install pytest
python -m pytest tests
```

Gerar o instalador (no Windows, com [Inno Setup 6](https://jrsoftware.org/isinfo.php) e [7-Zip](https://www.7-zip.org/)):

```bash
pip install -r requirements-build.txt
python build.py                    # cria dist/AutoClickPro-Setup.exe
```

**Publicar uma versão nova:** mude o número em `core/version.py` e mescle na `main`. O GitHub gera o instalador, testa em um Windows e publica na página de download.

Estrutura:
- `core/` — lógica de automação, sem UI (driver Windows, engine, OCR, ntfy, hotstrings, agendador)
- `studio/` — interface Estúdio (PySide6): `controller.py` liga as telas ao motor, `schema.py` descreve os campos de cada passo
- `ui/` — interface antiga (Tkinter), aberta com `--classica` ou se o PySide6 faltar
- `profiles/` — perfis e configurações do usuário (gitignored)
- `assets/` — ícones e recursos
- `installer/` — instalador do Windows (Inno Setup) e o teste dele

---

## 📜 Changelog resumido

| Versão | Destaques |
|--------|-----------|
| **v2.10** | Confere o macro antes de executar (passos incompletos, destinos removidos, teclas em conflito), esconde o app durante o macro, clica só enquanto a tecla está apertada e atualiza dentro do app |
| **v2.11** | Leitura de tela (OCR e busca de imagem) vira um download opcional: instalador menor, e o app só a carrega quando um macro usa |
| **v2.9** | Revisão do motor e da interface: dezenas de correções |
| **v2.8** | Interface Estúdio: telas novas com animações, modo escuro e claro, busca de ações, marcação de pontos com lupa e cliques por tempo. Siglas com Shift, como `:oi:`, passam a funcionar |
| **v2.7** | Correções: loops duplicados ao parar/iniciar rápido, parada no canto da tela em macros, vários monitores, sessão salva sozinha, repetições no perfil, gravador com arraste/duplo clique/teclas seguradas, `/resume` |
| **v2.2** | Mutex de instância única (Local namespace), refactor `core/ai_client.py` _(removida na v2.6)_ |
| **v2.1** | Step `http_request`, step `wait_pixel`, 9 comandos ntfy novos, agendador, templates de jogos (GPO, Naramo) e integrações (Discord, Telegram), correções de estabilidade |
| **v2.0** | Refactor modular core/ui, drag, wait_window, wait_image, call_macro, if/else, OCR click_text, stop conditions, gravador melhorado, monitoramento ntfy v2, agendador |
| **v1.0** | AutoClick, AutoKeyboard, Macro básico, Hotstrings, Perfis |

---

## 📜 Licença

[AGPL-3.0](LICENSE) — você pode usar, modificar e distribuir, mas qualquer modificação ou serviço derivado precisa também ser open source sob a mesma licença. **Não é permitido vender versões fechadas/modificadas deste app.**

---

## 🤝 Comunidade

- **Issues:** reporte bugs ou sugira features [aqui no GitHub](../../issues).
- **Pull Requests:** contribuições são bem-vindas.

---

## ⚠ Aviso

Este software é fornecido "como está", sem garantias. O uso de automação em jogos online pode violar os Termos de Serviço de alguns jogos — use por sua conta e risco.
