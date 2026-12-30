"""Comandos do sistema e da interface: tema e ajuda."""

from typing import Dict, List

from rich.table import Table
from rich.text import Text

from actions.intent_router import normalize_input
from ui import events, i18n

from . import _runtime as rt
from .base import Command


def _theme(arg: str) -> None:
    if events.active():
        rt.notice("Na janela, as cores são as do seu sistema. Os temas valem para o terminal.", "dim2", "·")
        return
    name = normalize_input(arg)
    name = {"amber": "ambar", "light": "claro", "blue": "kepler", "dark": "kepler"}.get(name, name)
    if arg and rt.theme.set_theme(name):
        rt.notice(f"Tema '{rt.theme.current_name}' ativado.")
        return
    if arg:
        rt.notice(f"Tema '{arg}' não existe.", "error", "✗")
    for name, p in rt.theme.PALETTES.items():
        line = Text(f"  {'●' if name == rt.theme.current_name else '○'} {name:<9}", p.accent)
        for color in (p.accent, p.second, p.ok, p.warn, p.error):
            line.append("██", color)
        line.append(f"  {p.label}", "dim2")
        rt.console.print(line)
    rt.console.print(Text("  Ctrl+T passa para o próximo. /theme + Tab mostra cada um antes de escolher.", "dim2"))


_WINDOW_KEYS = (
    ("Tab", i18n.localized("completa comandos, caminhos (~/ ou @) e frases", "completes commands, paths (~/ or @) and phrases")),
    ("↑ ↓", i18n.localized("volta às mensagens que você enviou", "goes back through messages you sent")),
    ("Shift+Enter", i18n.localized("quebra de linha", "line break")),
    ("Esc", i18n.localized("para a resposta, a fala ou o microfone", "stops the answer, speech or microphone")),
    ("Ctrl+M", i18n.localized("fala uma mensagem", "speaks a message")),
    ("Ctrl+N", i18n.localized("começa uma conversa nova", "starts a new conversation")),
    ("Ctrl+,", i18n.localized("abre as configurações", "opens settings")),
)
_TERMINAL_KEYS = (
    ("Tab", i18n.localized("completa comandos, modelos, temas, caminhos (~/ ou @) e frases", "completes commands, models, themes, paths (~/ or @) and phrases")),
    ("→", i18n.localized("aceita a sugestão em cinza, tirada do seu histórico", "accepts the gray suggestion from your history")),
    ("↑ ↓  Ctrl+R", i18n.localized("navega e busca no histórico", "navigates and searches history")),
    ("Shift+Tab", i18n.localized("alterna entre texto e híbrido", "toggles between text and hybrid")),
    ("Ctrl+T", i18n.localized("passa para o próximo tema", "switches to the next theme")),
    ("Ctrl+O", i18n.localized("escolhe o modelo de IA", "chooses the AI model")),
    ("PgUp PgDn", i18n.localized("rola a conversa, como a roda do mouse", "scrolls the conversation, like the mouse wheel")),
    ("Arrastar", i18n.localized("seleciona com o mouse e copia", "selects with the mouse and copies")),
    ("Alt+Enter", i18n.localized("quebra de linha", "line break")),
    ("Ctrl+C", i18n.localized("cancela a resposta em andamento, limpa a linha ou sai", "cancels the answer in progress, clears the line or exits")),
)


def _help(_: str) -> None:
    groups: Dict[str, List[Command]] = {}
    for command in rt.COMMANDS:
        groups.setdefault(command.group, []).append(command)
    table = Table.grid(padding=(0, 2))
    table.add_column(style="accent", no_wrap=True)
    table.add_column()
    for group, commands in groups.items():
        table.add_row("", "")
        table.add_row(Text(f"  {group}", "second"), "")
        for command in commands:
            table.add_row(f"  {command.names[0]} {command.usage}".rstrip(), command.help)
    table.add_row("", "")
    table.add_row(Text(i18n.pick(i18n.localized("  Teclado", "  Keyboard")), "second"), "")
    keys = _WINDOW_KEYS if events.active() else _TERMINAL_KEYS
    for key, action in keys:
        table.add_row(f"  {key}", i18n.pick(action))
    rt.console.print(table)
    rt.console.print(Text("\n  " + i18n.pick(i18n.localized(
        "Fale ou escreva naturalmente para o resto. /skills mostra o que sei fazer.",
        "Speak or write naturally for everything else. /skills shows what I can do.",
    )), "dim2"))
