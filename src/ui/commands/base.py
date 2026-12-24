"""Tipos e estado compartilhado entre os módulos de comandos."""

from pathlib import Path
from typing import Callable, Iterable, List, NamedTuple, Optional, Tuple

from config.paths import BASE_DIR


class Command(NamedTuple):
    """Comando interno."""

    names: Tuple[str, ...]
    help: str
    run: Callable[[str], None]
    group: str
    usage: str = ""
    arguments: Optional[Callable[[], Iterable[Tuple[str, str]]]] = None
    # Frases que acionam o mesmo comando por voz
    phrases: Tuple[str, ...] = ()
    # Frase com argumento, ex.: "mude seu nome para Sexta-feira"
    pattern: str = ""


EXPORT_DIR = BASE_DIR / "conversas"
# Arquivos criados por /salvar na conversa atual
_saved_copies: List[Path] = []
_models_cache: Tuple[float, dict] = (0.0, {})
