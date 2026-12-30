# ruff: noqa: F401
"""
Comandos internos ('/...'): fonte única para execução, autocompletar e ajuda.

A implementação fica dividida por domínio neste pacote. Este módulo mantém a fachada
(`COMMANDS`, `Command`, `handle_command`, `is_exit`, `find_command`) e os pontos de
personalização usados pelos testes e pelas interfaces.
"""

from config import config
from core import feedback, llm, settings, version
from memory.active_context import active_context
from skills import guardrails, policy
from ui import events, render, theme
from ui.live import screen
from ui.render import activity, notice
from ui.theme import console

from .base import Command, EXPORT_DIR, _models_cache, _saved_copies
from .conversation import (
    _compact, _conversations, _delete, _document, _examples, _export, _memory, _me,
    _preferences, _prompt, _redo, _reset,
)
from .modes import (
    _approval, _code, _diff, _engine, _llamafile, _model, _model_names, _offline, _performance, _place, _set_mode, _thinking, _transcription, _undo, _wake, _workspace,
)
from .providers import _brain, _eyes, _images, _key, _ktasks, _mcp, _remote
from .rated import _rate, _ratings
from .skills import _skill_arguments, _skills
from .system import _help, _theme
from .catalog import COMMANDS, EXIT_WORDS, find_command, handle_command, is_exit

__all__ = [
    "COMMANDS", "Command", "EXIT_WORDS", "EXPORT_DIR", "find_command", "handle_command", "is_exit",
]
