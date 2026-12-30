"""
Autocompletar da entrada: comandos com '/', argumentos dos comandos, caminhos de arquivo e frases prontas.
"""

import os
import re
from pathlib import Path
from typing import Iterable, Iterator

from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document

from actions.intent_router import normalize_input
from ui.commands import COMMANDS, find_command
from ui.examples import EXAMPLES

_PATH_RE = re.compile(r"(?:^|\s)@?((?:~|\.{1,2})?/[^\s]*|~)$|(?:^|\s)@([^\s]*)$")

# O Tab sugere os mesmos exemplos da tela inicial e do /examples (ui/examples.py)
SUGGESTIONS = tuple((example.text, example.group.lower()) for example in EXAMPLES)


def complete_path(fragment: str, limit: int = 60) -> Iterator[Completion]:
    """Sugere arquivos e pastas; pastas terminam em '/' para continuar navegando com Tab."""
    if fragment == "~":
        yield Completion("~/", start_position=-1, display_meta="pasta pessoal")
        return
    directory, _, prefix = fragment.rpartition("/")
    base = Path(os.path.expanduser(directory + "/" if directory or fragment.startswith("/") else "."))
    try:
        entries = sorted(os.scandir(base), key=lambda e: (not e.is_dir(), e.name.lower()))
    except OSError:
        return
    wanted = normalize_input(prefix)
    for entry in entries:
        if not normalize_input(entry.name).startswith(wanted) or (entry.name.startswith(".") and not prefix.startswith(".")):
            continue
        is_dir = entry.is_dir()
        yield Completion(
            entry.name + ("/" if is_dir else ""), start_position=-len(prefix), display_meta="pasta" if is_dir else ""
        )
        limit -= 1
        if not limit:
            return


class AssistantCompleter(Completer):
    """Escolhe o tipo de sugestão conforme o que está antes do cursor."""

    def __init__(self, *, gui: bool = False) -> None:
        self._gui = gui

    def get_completions(self, document: Document, complete_event: CompleteEvent) -> Iterable[Completion]:
        """Gera as sugestões para o texto atual."""
        text = document.text_before_cursor

        if re.fullmatch(r"/[^\s/]*", text):
            yield from self._commands(text)
            return
        command = re.fullmatch(r"(/[^\s/]+)\s+(.*)", text)
        if command:
            yield from self._arguments(command[1], command[2])
            return
        path = _PATH_RE.search(text)
        if path:
            yield from complete_path(path[1] if path[1] is not None else path[2])
            return
        # Frases só quando o usuário pede com Tab, para não poluir a digitação
        if complete_event.completion_requested:
            if not text.strip():
                yield from self._commands("/", replace=len(text))
            yield from self._phrases(text)

    def _commands(self, text: str, replace: int = -1) -> Iterator[Completion]:
        wanted = normalize_input(text)
        start = -(len(text) if replace < 0 else replace)
        for command in COMMANDS:
            if self._gui and not command.gui:
                continue
            name = next((n for n in command.names if normalize_input(n).startswith(wanted)), None)
            if name:
                suffix = " " if command.arguments else ""
                yield Completion(name + suffix, start_position=start, display=name, display_meta=command.help)

    @staticmethod
    def _arguments(name: str, typed: str) -> Iterator[Completion]:
        command = find_command(name)
        if not command or not command.arguments:
            return
        wanted = normalize_input(typed)
        for value, meta in command.arguments():
            if normalize_input(value).startswith(wanted):
                yield Completion(value, start_position=-len(typed), display_meta=meta)

    @staticmethod
    def _phrases(text: str) -> Iterator[Completion]:
        wanted = normalize_input(text)
        matches = [(p, m) for p, m in SUGGESTIONS if normalize_input(p).startswith(wanted)]
        if not matches and len(wanted) >= 3:
            matches = [(p, m) for p, m in SUGGESTIONS if wanted in normalize_input(p)]
        for phrase, meta in matches:
            yield Completion(phrase, start_position=-len(text), display_meta=meta)
