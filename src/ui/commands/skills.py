"""Consulta e configuração de permissões das habilidades."""

from typing import List, Tuple

from rich.table import Table
from rich.text import Text

from actions.intent_router import normalize_input
from memory.fast_cache import fast_cache
from skills import policy
from skills.registry import registry
from ui import i18n

from . import _runtime as rt


_LEVEL_WORDS = {
    "livre": policy.FREE, "ligar": policy.FREE, "on": policy.FREE, "permitir": policy.FREE,
    "free": policy.FREE, "allow": policy.FREE, "allowed": policy.FREE,
    "perguntar": policy.ASK, "pergunte": policy.ASK, "ask": policy.ASK,
    "desligada": policy.OFF, "desligar": policy.OFF, "off": policy.OFF, "bloquear": policy.OFF,
    "block": policy.OFF, "blocked": policy.OFF, "disabled": policy.OFF, "disable": policy.OFF,
    "enable": policy.FREE, "enabled": policy.FREE,
}
_LEVEL_EN = {
    policy.FREE: "use when you ask; impactful actions still ask for authorization",
    policy.ASK: "asks for authorization every time",
    policy.OFF: "never uses",
}


def _skills(arg: str) -> None:
    if arg:
        _skill_level(arg)
        return
    table = Table.grid(padding=(0, 2))
    table.add_column(style="accent")
    table.add_column(max_width=90)
    for skill in sorted(registry.all(), key=lambda s: s.name):
        text = Text(rt.config.TOOL_BRIEFS.get(skill.name, skill.description))
        if skill.name in rt.config.ONLINE_SKILLS:
            text.append("  (desativada: offline)" if rt.config.OFFLINE_MODE else "  (usa internet)", "second")
        if policy.summary(skill.name) != policy.FREE:
            text.append(f"  ({policy.summary(skill.name)})", "warn")
        table.add_row(f"  {skill.name}", text)
    rt.console.print()
    rt.console.print(table)
    rt.console.print(Text("\n  /skills <nome> mostra o que ela pode fazer; /skills <nome> [ação] livre (free), perguntar (ask) ou desligada (off) muda.", "dim2"))


def _skill_level(arg: str) -> None:
    """Mostra ou muda a permissão de uma habilidade ('docker perguntar') ou de uma ação ('terminal exec desligada')."""
    words = normalize_input(arg).split()
    skill = registry.get(words[0])
    level = _LEVEL_WORDS.get(words[-1]) if len(words) > 1 else None
    if not skill or len(words) > 3 or (len(words) > 1 and not level):
        names = ", ".join(sorted(s.name for s in registry.all()))
        rt.notice(f"Use /skills <nome> [ação] livre (free), perguntar (ask) ou desligada (off). Nomes: {names}.", "warn", "·")
        return
    info = policy.info(skill.name)
    if level:
        action = words[1] if len(words) == 3 else ""
        try:
            policy.set_level(skill.name, action, level)
        except ValueError as exc:
            rt.notice(str(exc), "error", "✗")
            return
        fast_cache.clear()
        label = next((text for names, text in info.actions if action in names.split()), "") if action else ""
        rt.notice(f"{info.title}{f', {label.lower()}' if label else ''}: {level} ({policy.LEVELS[level]}).")
        return
    rt.notice(f"{info.title}: {policy.own_level(skill.name)} ({policy.LEVELS[policy.own_level(skill.name)]}).", "accent", "·")
    width = max((len(text) for _, text in info.actions), default=0) + 2
    for names, text in info.actions:
        rt.console.print(Text(f"  {names.split()[0]:<14}", "accent") + Text(f"{text:<{width}}") + Text(policy.own_level(skill.name, names.split()[0]), "dim2"))
    if info.asks:
        rt.notice(f"Sempre pede autorização para: {info.asks[0].lower()}{info.asks[1:]}.", "dim2", "·")


_LEVEL_VALUES = {
    policy.FREE: ("livre", "free"),
    policy.ASK: ("perguntar", "ask"),
    policy.OFF: ("desligada", "off"),
}


def _skill_arguments() -> List[Tuple[str, str]]:
    options = []
    english = i18n.language() != "pt"
    for skill in sorted(registry.all(), key=lambda s: s.name):
        options.append((f"{skill.name} ", policy.info(skill.name).title))
        options += [
            (f"{skill.name} {_LEVEL_VALUES[level][1 if english else 0]}",
             i18n.localized(text, _LEVEL_EN.get(level, text)))
            for level, text in policy.LEVELS.items()
        ]
    return options
