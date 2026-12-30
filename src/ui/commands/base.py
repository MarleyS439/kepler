"""Tipos e estado compartilhado entre os módulos de comandos."""

from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Tuple

from config.paths import BASE_DIR
from ui import i18n


class Command:
    """Comando interno; a descrição (ajuda, grupo e uso) segue o locale do sistema."""

    def __init__(
        self,
        names: Tuple[str, ...],
        help: Any,
        run: Callable[[str], None],
        group: Any,
        usage: Any = "",
        arguments: Optional[Callable[[], Iterable[Tuple[str, Any]]]] = None,
        phrases: Tuple[str, ...] = (),
        pattern: str = "",
        gui: bool = False,
    ) -> None:
        self.names = tuple(names)
        self._help = help
        self.run = run
        self._group = group
        self._usage = usage
        self._arguments = arguments
        self.arguments = (
            (lambda fn=arguments: [(value, i18n.pick(meta)) for value, meta in fn()]) if arguments else None
        )
        # Frases que acionam o mesmo comando por voz
        self.phrases = tuple(phrases)
        # Frase com argumento, ex.: "mude seu tema para nord"
        self.pattern = pattern
        # Se aparece no autocompletar '/' da caixa de texto na GUI (os demais ficam só no terminal / Kepler Code)
        self.gui = gui

    @property
    def help(self) -> str:
        return i18n.pick(self._help)

    @property
    def group(self) -> str:
        return i18n.pick(self._group)

    @property
    def usage(self) -> str:
        return i18n.pick(self._usage)

    def __repr__(self) -> str:
        return f"Command(names={self.names!r}, group={self.group!r})"


EXPORT_DIR = BASE_DIR / "conversas"
# Arquivos criados por /export na conversa atual
_saved_copies: List[Path] = []
_models_cache: Tuple[float, dict] = (0.0, {})
