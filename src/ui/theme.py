"""
Temas visuais do terminal, compartilhados entre as saídas (Rich) e o prompt (prompt_toolkit).
"""

from dataclasses import dataclass
from functools import lru_cache
from typing import Dict

from prompt_toolkit.styles import Style as PromptStyle
from rich.console import Console
from rich.theme import Theme as RichTheme

from core import settings


@dataclass(frozen=True)
class Palette:
    """Cores de um tema."""

    label: str
    accent: str
    second: str
    ok: str
    warn: str
    error: str
    dim: str
    surface: str


PALETTES: Dict[str, Palette] = {
    "jarvis": Palette("Reator azul", "#4cc9f0", "#f9a826", "#57cc99", "#f9c74f", "#f25c54", "#6c7a89", "#1b2733"),
    "ambar": Palette("Terminal âmbar", "#ffb000", "#ff7b00", "#b8c94a", "#ffd166", "#ef6351", "#8a7350", "#2a2012"),
    "matrix": Palette("Fósforo verde", "#39d353", "#a3f7b5", "#39d353", "#d4d04a", "#f25c54", "#5c7a64", "#12241a"),
    "dracula": Palette("Dracula", "#bd93f9", "#ff79c6", "#50fa7b", "#f1fa8c", "#ff5555", "#7483b5", "#343746"),
    "nord": Palette("Nord", "#88c0d0", "#d08770", "#a3be8c", "#ebcb8b", "#bf616a", "#7b88a1", "#3b4252"),
    "claro": Palette("Para terminal claro", "#0969da", "#bc4c00", "#1a7f37", "#9a6700", "#cf222e", "#6e7781", "#dde3ea"),
}
DEFAULT_THEME = "jarvis"

_saved = settings.load().get("theme")
current_name: str = _saved if _saved in PALETTES else DEFAULT_THEME


def palette() -> Palette:
    """Cores do tema ativo."""
    return PALETTES[current_name]


def _rich_theme(p: Palette) -> RichTheme:
    return RichTheme({
        "accent": p.accent, "second": p.second, "ok": p.ok, "warn": p.warn, "error": p.error, "dim2": p.dim,
        "heading": f"bold {p.accent}", "code": p.second, "strong": "bold",
    })


console = Console(theme=_rich_theme(palette()), highlight=False)


def set_theme(name: str) -> bool:
    """Ativa e salva um tema. Retorna False se ele não existir."""
    global current_name
    if name not in PALETTES:
        return False
    current_name = name
    console.push_theme(_rich_theme(palette()))
    settings.save(theme=name)
    return True


@lru_cache(maxsize=None)
def prompt_style(name: str) -> PromptStyle:
    """Estilo da barra de digitação e do menu de autocompletar para um tema."""
    p = PALETTES[name]
    return PromptStyle.from_dict({
        "prompt": f"bold {p.accent}",
        "auto-suggestion": p.dim,
        "question": f"bold {p.warn}",
        "frame": p.dim,
        "frame.title": f"bold {p.accent}",
        "toolbar": p.dim,
        "toolbar.mode": f"bold {p.accent}",
        "toolbar.key": p.second,
        "completion-menu": f"bg:{p.surface}",
        "completion-menu.completion": f"bg:{p.surface} {p.accent}",
        "completion-menu.completion.current": f"noreverse bg:{p.accent} {p.surface} bold",
        "completion-menu.meta.completion": f"bg:{p.surface} {p.dim}",
        "completion-menu.meta.completion.current": f"noreverse bg:{p.accent} {p.surface}",
        "scrollbar.background": f"bg:{p.surface}",
        "scrollbar.button": f"bg:{p.dim}",
    })
