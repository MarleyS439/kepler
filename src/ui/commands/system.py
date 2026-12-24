"""Comandos do sistema e da interface: nome, tema, status, versão e ajuda."""

from typing import Dict, List

import psutil
from rich.table import Table
from rich.text import Text

from actions.intent_router import normalize_input
from core import version
from memory.memory import get_history_token_estimate
from ui import events, render

from . import _runtime as rt
from .base import Command


def _name(arg: str) -> None:
    if not arg:
        rt.notice(f"Eu me chamo {rt.config.ASSISTANT_NAME}. Troque com /nome <novo nome>.", "dim2", "·")
        return
    try:
        rt.notice(rt.config.set_assistant_name(arg))
    except ValueError as exc:
        rt.notice(str(exc), "error", "✗")
        return
    word = rt.config.wake_word()[0]
    if word != rt.config.ASSISTANT_NAME:
        rt.notice(f"Por voz (/wake), continue chamando '{word}': não há detector treinado para o nome novo.", "dim2", "·")


def _theme(arg: str) -> None:
    if events.active():
        rt.notice("Na janela, as cores são as do seu sistema. Os temas valem para o terminal.", "dim2", "·")
        return
    if arg and rt.theme.set_theme(normalize_input(arg)):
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
    rt.console.print(Text("  Ctrl+T passa para o próximo. /tema + Tab mostra cada um antes de escolher.", "dim2"))


def _meter(percent: float, width: int = 20) -> Text:
    filled = round(min(100.0, percent) * width / 100)
    style = "error" if percent >= 90 else "warn" if percent >= 70 else "ok"
    return Text("━" * filled, style) + Text("━" * (width - filled), "dim2") + Text(f" {percent:.0f}%")


def _about(_: str) -> None:
    """Versão, commit e ambiente desta instalação."""
    data = version.info()
    table = Table.grid(padding=(0, 2))
    table.add_column(style="dim2", justify="right")
    table.add_column()
    table.add_row("Versão", Text(data["full"], "accent"))
    table.add_row("Python", data["python"])
    table.add_row("Sistema", data["system"])
    table.add_row("Licença", data["license"])
    table.add_row("Código", data["repository"])
    rt.console.print()
    rt.console.print(table)
    rt.console.print(Text("  Na janela, a mesma versão fica em Configurações → Sobre o Kepler. O /status também a mostra.", "dim2"))


def _status(_: str) -> None:
    from core import cloud

    memory, disk = psutil.virtual_memory(), psutil.disk_usage("/")
    used = get_history_token_estimate()
    document = rt.active_context.get_active_document()
    models = rt.config.get_available_models()
    table = Table.grid(padding=(0, 2))
    table.add_column(style="dim2", justify="right")
    table.add_column()
    table.add_row("Versão", version.full())
    table.add_row("CPU", _meter(psutil.cpu_percent(interval=0.3)))
    table.add_row("RAM", _meter(memory.percent) + Text(f"  {memory.available / 1024**3:.1f} GB livres", "dim2"))
    table.add_row("Disco", _meter(disk.percent) + Text(f"  {disk.free / 1024**3:.0f} GB livres", "dim2"))
    table.add_row("Contexto", _meter(used * 100 / rt.config.NUM_CTX) + Text(f"  ~{used} de {rt.config.NUM_CTX} tokens", "dim2"))
    table.add_row("Ollama", Text(f"ativo, {len(models)} modelos", "ok") if models else Text("sem resposta", "error"))
    table.add_row("Modelo", rt.config.model_label() if cloud.active() else f"{rt.config.OLLAMA_MODEL} · {rt.config.NUM_THREAD} núcleos")
    table.add_row("Modo", f"{render.mode_name()} · {'offline' if rt.config.OFFLINE_MODE else 'online'}")
    table.add_row("Documento", document["name"] if document else Text("nenhum", "dim2"))
    rt.console.print()
    rt.console.print(table)


_WINDOW_KEYS = (
    ("Tab", "completa comandos, caminhos (~/ ou @) e frases"),
    ("↑ ↓", "volta às mensagens que você enviou"),
    ("Shift+Enter", "quebra de linha"),
    ("Esc", "para a resposta, a fala ou o microfone"),
    ("Ctrl+M", "fala uma mensagem"),
    ("Ctrl+N", "começa uma conversa nova"),
    ("Ctrl+,", "abre as configurações"),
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
    table.add_row(Text("  Teclado", "second"), "")
    for key, action in _WINDOW_KEYS if events.active() else (
        ("Tab", "completa comandos, modelos, temas, caminhos (~/ ou @) e frases"),
        ("→", "aceita a sugestão em cinza, tirada do seu histórico"),
        ("↑ ↓  Ctrl+R", "navega e busca no histórico"),
        ("Shift+Tab", "alterna entre texto e híbrido"),
        ("Ctrl+T", "passa para o próximo tema"),
        ("Ctrl+O", "escolhe o modelo de IA"),
        ("PgUp PgDn", "rola a conversa, como a roda do mouse"),
        ("Arrastar", "seleciona com o mouse e copia"),
        ("Alt+Enter", "quebra de linha"),
        ("Ctrl+C", "cancela a resposta em andamento, limpa a linha ou sai"),
    ):
        table.add_row(f"  {key}", action)
    rt.console.print(table)
    rt.console.print(Text("\n  Fale ou escreva naturalmente para o resto. /skills mostra o que sei fazer.", "dim2"))
