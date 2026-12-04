"""
Saída para interfaces gráficas: quando há uma ligada, o que iria para o terminal vira um evento.
"""

from typing import Any, Callable, Optional

_sink: Optional[Callable[..., None]] = None


def attach(sink: Optional[Callable[..., None]]) -> None:
    """Liga a interface que vai receber os eventos, no formato sink(tipo, **dados)."""
    global _sink
    _sink = sink


def active() -> bool:
    """Indica se há uma interface gráfica no lugar do terminal."""
    return _sink is not None


def emit(kind: str, **data: Any) -> bool:
    """Envia um evento. Retorna False se a saída for o terminal, e quem chamou deve escrever nele."""
    if _sink is None:
        return False
    _sink(kind, **data)
    return True
