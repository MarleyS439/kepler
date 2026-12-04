"""
Campo de digitação com autocompletar, histórico persistente, sugestão em cinza e barra de estado.
"""

import os
import re
import sys
from typing import Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.application.current import get_app
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.buffer import CompletionState
from prompt_toolkit.completion import CompleteEvent, get_common_complete_suffix
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.shortcuts import CompleteStyle

from config import config
from config.paths import BASE_DIR
from memory.memory import get_history_token_estimate
from ui import theme
from ui.completion import JarvisCompleter
from ui.render import mode_name

HISTORY_FILE = BASE_DIR / "input_history"
EXIT = "/sair"

_session: Optional[PromptSession] = None
_completer = JarvisCompleter()


def _bindings() -> KeyBindings:
    keys = KeyBindings()

    @keys.add("tab")
    def _(event: KeyPressEvent) -> None:
        """
        Avança no menu; com uma única opção, completa direto.
        As opções são calculadas aqui, e não por start_completion(), porque ele ignora o Tab
        enquanto a busca disparada pela digitação ainda não terminou.
        """
        buffer = event.current_buffer
        if buffer.complete_state and buffer.complete_state.current_completion:
            buffer.complete_next()
            return
        request = CompleteEvent(completion_requested=True)
        options = list(_completer.get_completions(buffer.document, request))
        if len(options) == 1:
            buffer.apply_completion(options[0])
        elif options:
            common = get_common_complete_suffix(buffer.document, options)
            if common:
                buffer.insert_text(common)
                options = list(_completer.get_completions(buffer.document, request))
            buffer.complete_state = CompletionState(buffer.document, options)
            if not common:
                buffer.complete_next()

    @keys.add("enter", filter=Condition(lambda: bool(_selected_completion())))
    def _(event: KeyPressEvent) -> None:
        """Com um item destacado, Enter o aceita; comandos completos já são executados."""
        buffer = event.current_buffer
        buffer.complete_state = None
        if re.fullmatch(r"/\S+", buffer.text):
            buffer.validate_and_handle()

    @keys.add("escape", "enter")
    def _(event: KeyPressEvent) -> None:
        """Alt+Enter insere uma quebra de linha."""
        event.current_buffer.insert_text("\n")

    @keys.add("s-tab", filter=Condition(lambda: not get_app().current_buffer.complete_state))
    def _(event: KeyPressEvent) -> None:
        """Shift+Tab alterna a modalidade sem perder o que foi digitado."""
        config.set_mode("hibrido" if not config.SPEAK_ENABLED else "texto")
        event.app.invalidate()

    @keys.add("c-c")
    def _(event: KeyPressEvent) -> None:
        """Ctrl+C fecha o menu, depois limpa a linha e, com ela vazia, encerra."""
        if event.current_buffer.complete_state and not event.current_buffer.text:
            event.current_buffer.cancel_completion()
        elif event.current_buffer.text:
            event.current_buffer.reset()
        else:
            event.app.exit(result=EXIT)

    return keys


def _selected_completion() -> bool:
    state = get_app().current_buffer.complete_state
    return bool(state and state.current_completion)


def _toolbar() -> StyleAndTextTuples:
    used = min(100, round(get_history_token_estimate() * 100 / config.NUM_CTX))
    key, mode = "class:bottom-toolbar.key", "class:bottom-toolbar.mode"
    items: StyleAndTextTuples = [
        (mode, f"  {mode_name()}"),
        ("", f" · {config.OLLAMA_MODEL} · {'offline' if config.OFFLINE_MODE else 'online'} · contexto {used}%"),
    ]
    if get_app().output.get_size().columns >= 90:
        items += [("", "     "), (key, "Tab"), ("", " completa  "), (key, "Shift+Tab"), ("", " modo  "), (key, "→"), ("", " aceita sugestão")]
    return items


def _get_session() -> PromptSession:
    global _session
    if _session is None:
        # O histórico pode conter dados pessoais: só o próprio usuário pode ler
        os.close(os.open(HISTORY_FILE, os.O_CREAT | os.O_APPEND, 0o600))
        _session = PromptSession(
            history=FileHistory(str(HISTORY_FILE)),
            auto_suggest=AutoSuggestFromHistory(),
            completer=_completer,
            complete_in_thread=True,
            complete_while_typing=Condition(lambda: bool(re.match(r"/|.*(?:^|\s)@", get_app().current_buffer.text))),
            complete_style=CompleteStyle.COLUMN,
            reserve_space_for_menu=9,
            key_bindings=_bindings(),
            bottom_toolbar=_toolbar,
        )
    return _session


def read_line(default: str = "") -> str:
    """
    Lê uma mensagem do usuário. Ctrl+D encerra o assistente.

    Args:
        default: Texto já preenchido no campo.
    """
    try:
        if not sys.stdin.isatty():
            return input().strip()
        print()
        text = _get_session().prompt(
            [("class:prompt", "❯ ")], style=theme.prompt_style(), default=default,
            pre_run=(lambda: get_app().current_buffer.start_completion()) if default else None,
        )
    except EOFError:
        return EXIT
    except KeyboardInterrupt:
        return EXIT
    # '@~/arquivo' serve para chamar o autocompletar; o modelo recebe só o caminho
    return re.sub(r"(?<!\S)@(?=[\w~./])", "", text).strip()
