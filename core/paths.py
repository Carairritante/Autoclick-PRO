"""Constantes de caminho compartilhadas entre core/ e ui/.

Centraliza PROJECT_ROOT e subpastas para evitar import circular entre
core/engine.py (que precisa de PROFILES_DIR para call_macro) e ui/app.py
(que define _ROOT historicamente).
"""
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if "__compiled__" in globals():
    # No .exe do Nuitka o código roda de uma pasta temporária, apagada ao fechar.
    # Usa a mesma pasta do instalar.bat, então os perfis valem para os dois.
    PROFILES_DIR = os.path.join(os.environ["LOCALAPPDATA"], "AutoClickPro", "profiles")
else:
    PROFILES_DIR = os.path.join(PROJECT_ROOT, "profiles")
NTFY_CONFIG_PATH = os.path.join(PROFILES_DIR, "ntfy.json")
HOTSTRINGS_PATH  = os.path.join(PROFILES_DIR, "hotstrings.json")
ONBOARDING_PATH  = os.path.join(PROFILES_DIR, "onboarding.json")
SCHEDULER_PATH   = os.path.join(PROFILES_DIR, "scheduler.json")
PERSISTENT_VARS_PATH = os.path.join(PROFILES_DIR, "persistent_vars.json")
SESSION_PATH = os.path.join(PROFILES_DIR, "session.json")
TARGETS_PATH = os.path.join(PROFILES_DIR, "targets.json")
WINDOW_PATH = os.path.join(PROFILES_DIR, "window.json")
ERROR_LOG_PATH = os.path.join(os.path.dirname(PROFILES_DIR), "error.log")
