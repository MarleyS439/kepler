"""
Comandos internos ('/...'): fonte única para execução, autocompletar e ajuda.
"""

import difflib
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

import psutil
import requests
from rich.table import Table
from rich.text import Text

from actions.intent_router import normalize_input
from config import config
from config.paths import BASE_DIR
from core import llm, settings
from memory.active_context import active_context
from memory.fast_cache import fast_cache
from memory.memory import HISTORY, compact_history, get_history_token_estimate, reset_history
from skills.maps import location
from skills.registry import registry
from ui import render, theme
from ui.render import activity, notice
from ui.theme import console

EXPORT_DIR = BASE_DIR / "conversas"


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


def _set_mode(mode: str) -> Callable[[str], None]:
    def run(_: str) -> None:
        notice(config.set_mode(mode))

    return run


def _offline(enabled: bool) -> Callable[[str], None]:
    def run(_: str) -> None:
        notice(config.set_offline_mode(enabled))
        fast_cache.clear()

    return run


def _wake(arg: str) -> None:
    enabled = normalize_input(arg) not in ("off", "desligar", "nao", "0")
    notice(config.set_wakeword(enabled))


_models_cache: Tuple[float, Dict[str, float]] = (0.0, {})


def _model_names() -> List[Tuple[str, str]]:
    """Modelos e tamanhos para o autocompletar, sem consultar o Ollama a cada tecla."""
    global _models_cache
    if time.monotonic() - _models_cache[0] > 15 or not _models_cache[1]:
        _models_cache = (time.monotonic(), config.get_model_sizes())
    return [
        (name, f"{size:.1f} GB{' · em uso' if name == config.OLLAMA_MODEL else ''}".replace(".", ",", 1))
        for name, size in _models_cache[1].items()
    ]


def _model(arg: str) -> None:
    if not arg:
        models = _model_names()
        if not models:
            notice("O Ollama não está respondendo. Inicie com: sudo systemctl start ollama", "error", "✗")
            return
        for name, detail in models:
            active = name == config.OLLAMA_MODEL
            console.print(Text(f"  {'●' if active else '○'} {name:<24}", "accent" if active else "") + Text(detail, "dim2"))
        console.print(Text("  Ctrl+O abre a lista na barra. Modelos menores usam menos memória e CPU.", "dim2"))
        return
    previous = config.OLLAMA_MODEL
    message = config.set_model(arg)
    if config.OLLAMA_MODEL == previous and not previous.lower().startswith(arg.lower()):
        notice(message, "error", "✗")
        return
    settings.save(model=config.OLLAMA_MODEL)
    fast_cache.clear()
    llm.warmup_async()
    notice(f"{message} (carregando em segundo plano)")


def _performance(arg: str) -> None:
    name = normalize_input(arg)
    if name in config.CPU_PROFILES:
        notice(config.set_cpu_profile(name))
        llm.warmup_async()
        return
    if arg:
        notice(f"Perfil '{arg}' não existe.", "error", "✗")
    for profile, (threads, text) in config.CPU_PROFILES.items():
        active = profile == config.CPU_PROFILE
        console.print(Text(f"  {'●' if active else '○'} {profile:<12}", "accent" if active else "") + Text(f"{threads} núcleos · {text}", "dim2"))


def _place(arg: str) -> None:
    choice = normalize_input(arg)
    saved = location.saved_place()
    if choice in ("apagar", "limpar", "esquecer"):
        location.forget()
        notice("Apaguei seu local e a permissão para detectá-lo.")
        return
    if not arg:
        notice(f"Seu local: {saved.name}." if saved else "Nenhum local salvo. Use /local <endereço> ou /local auto.", "dim2", "·")
        return
    if config.OFFLINE_MODE:
        notice("Preciso da internet para isso. Use /online.", "warn", "·")
        return
    activity.start("Localizando")
    try:
        if choice in ("auto", "detectar"):
            location.save_place(None)
            location.detect()
            message = registry.execute("maps", action="where")
        else:
            place = registry.get("maps").geocode(arg)
            location.save_place(place)
            message = f"Local salvo: {place.name}."
    except location.LocationError as exc:
        activity.stop()
        notice(str(exc), "error", "✗")
        return
    except requests.exceptions.RequestException:
        activity.stop()
        notice("O serviço de mapas não respondeu. Tente de novo em instantes.", "error", "✗")
        return
    finally:
        activity.stop()
    fast_cache.clear()
    notice(message)


def _gemini(arg: str) -> None:
    mode = {"on": "auto", "ligar": "auto", "desligar": "off", "ask": "perguntar"}.get(normalize_input(arg), normalize_input(arg))
    if mode in config.GEMINI_MODES:
        notice(config.set_gemini_mode(mode))
    elif arg:
        notice("Use /gemini auto, perguntar ou off. Para uma pergunta: \"pergunte ao Gemini ...\".", "warn", "·")
    else:
        for name, text in config.GEMINI_MODES.items():
            active = name == config.GEMINI_MODE
            console.print(Text(f"  {'●' if active else '○'} {name:<10}", "accent" if active else "") + Text(text, "dim2"))


def _name(arg: str) -> None:
    if not arg:
        notice(f"Eu me chamo {config.ASSISTANT_NAME}. Troque com /nome <novo nome>.", "dim2", "·")
        return
    try:
        notice(config.set_assistant_name(arg))
    except ValueError as exc:
        notice(str(exc), "error", "✗")
        return
    word = config.wake_word()[0]
    if word != config.ASSISTANT_NAME:
        notice(f"Por voz (/wake), continue chamando '{word}': não há detector treinado para o nome novo.", "dim2", "·")


def _theme(arg: str) -> None:
    if arg and theme.set_theme(normalize_input(arg)):
        notice(f"Tema '{theme.current_name}' ativado.")
        return
    if arg:
        notice(f"Tema '{arg}' não existe.", "error", "✗")
    for name, p in theme.PALETTES.items():
        line = Text(f"  {'●' if name == theme.current_name else '○'} {name:<9}", p.accent)
        for color in (p.accent, p.second, p.ok, p.warn, p.error):
            line.append("██", color)
        line.append(f"  {p.label}", "dim2")
        console.print(line)
    console.print(Text("  Ctrl+T passa para o próximo. /tema + Tab mostra cada um antes de escolher.", "dim2"))


def _meter(percent: float, width: int = 20) -> Text:
    filled = round(min(100.0, percent) * width / 100)
    style = "error" if percent >= 90 else "warn" if percent >= 70 else "ok"
    return Text("━" * filled, style) + Text("━" * (width - filled), "dim2") + Text(f" {percent:.0f}%")


def _status(_: str) -> None:
    memory, disk = psutil.virtual_memory(), psutil.disk_usage("/")
    used = get_history_token_estimate()
    document = active_context.get_active_document()
    models = config.get_available_models()
    table = Table.grid(padding=(0, 2))
    table.add_column(style="dim2", justify="right")
    table.add_column()
    table.add_row("CPU", _meter(psutil.cpu_percent(interval=0.3)))
    table.add_row("RAM", _meter(memory.percent) + Text(f"  {memory.available / 1024**3:.1f} GB livres", "dim2"))
    table.add_row("Disco", _meter(disk.percent) + Text(f"  {disk.free / 1024**3:.0f} GB livres", "dim2"))
    table.add_row("Contexto", _meter(used * 100 / config.NUM_CTX) + Text(f"  ~{used} de {config.NUM_CTX} tokens", "dim2"))
    table.add_row("Ollama", Text(f"ativo, {len(models)} modelos", "ok") if models else Text("sem resposta", "error"))
    table.add_row("Modelo", f"{config.OLLAMA_MODEL} · {config.NUM_THREAD} núcleos")
    table.add_row("Modo", f"{render.mode_name()} · {'offline' if config.OFFLINE_MODE else 'online'}")
    table.add_row("Documento", document["name"] if document else Text("nenhum", "dim2"))
    console.print()
    console.print(table)


def _skills(_: str) -> None:
    table = Table.grid(padding=(0, 2))
    table.add_column(style="accent")
    table.add_column(max_width=90)
    for skill in sorted(registry.all(), key=lambda s: s.name):
        online = skill.name in config.ONLINE_SKILLS
        text = Text(config.TOOL_BRIEFS.get(skill.name, skill.description))
        if online:
            text.append("  (desativada: offline)" if config.OFFLINE_MODE else "  (usa internet)", "second")
        table.add_row(f"  {skill.name}", text)
    console.print()
    console.print(table)


def _document(arg: str) -> None:
    document = active_context.get_active_document()
    if not document:
        notice("Nenhum documento ativo. Peça para ler um PDF, planilha ou arquivo.", "dim2", "·")
    elif normalize_input(arg) in ("limpar", "fechar", "clear"):
        active_context.clear()
        notice(f"'{document['name']}' deixou de ser o documento ativo.")
    else:
        notice(f"{document['name']} ({document['type']}), {len(document.get('full_text', ''))} caracteres. Feche com /doc limpar.")


def _last_answer() -> str:
    return next((m["content"] for m in reversed(HISTORY) if m["role"] == "assistant" and m.get("content")), "")


def _copy(_: str) -> None:
    answer = _last_answer()
    if not answer:
        notice("Ainda não há resposta para copiar.", "dim2", "·")
        return
    result = registry.execute("clipboard", action="write", content=answer)
    if result.startswith("Erro"):
        notice(result, "error", "✗")
    else:
        notice("Última resposta copiada.")


def _export(arg: str) -> None:
    turns = [m for m in HISTORY if m["role"] in ("user", "assistant") and m.get("content")]
    if not turns:
        notice("A conversa está vazia.", "dim2", "·")
        return
    now = datetime.now()
    path = Path(arg).expanduser() if arg else EXPORT_DIR / f"{now:%Y-%m-%d_%H%M%S}.md"
    if path.exists():
        notice(f"{path} já existe; escolha outro nome.", "error", "✗")
        return
    body = "\n\n".join(f"**{'Você' if m['role'] == 'user' else config.ASSISTANT_NAME}:** {m['content']}" for m in turns)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# Conversa de {now:%d/%m/%Y %H:%M}\n\n{body}\n", encoding="utf-8")
    except OSError as exc:
        notice(f"Não foi possível salvar: {exc}", "error", "✗")
        return
    notice(f"Conversa salva em {path}")


def _compact(_: str) -> None:
    before = get_history_token_estimate()
    activity.start("Resumindo a conversa")
    try:
        ok, result = compact_history()
    finally:
        activity.stop()
    if not ok:
        notice(result, "warn", "·")
        return
    notice(f"Conversa compactada: ~{before} → ~{get_history_token_estimate()} tokens.")
    console.print(Text(result, "dim2"))


def _reset(_: str) -> None:
    reset_history()
    fast_cache.clear()
    notice("Conversa zerada.")


def _help(_: str) -> None:
    groups: Dict[str, List[Command]] = {}
    for command in COMMANDS:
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
    for key, action in (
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
    console.print(table)
    console.print(Text("\n  Fale ou escreva naturalmente para o resto. /skills mostra o que sei fazer.", "dim2"))


COMMANDS: Tuple[Command, ...] = (
    Command(("/texto", "/text"), "digitar e ler, sem áudio", _set_mode("texto"), "Modo", phrases=("modo texto", "ativar modo texto")),
    Command(("/hibrido", "/híbrido", "/hybrid"), "digitar e ouvir a resposta", _set_mode("hibrido"), "Modo", phrases=("modo hibrido", "ativar modo hibrido")),
    Command(("/voz", "/voice"), "falar e ouvir", _set_mode("voz"), "Modo", phrases=("modo voz", "ativar modo voz")),
    Command(("/wake", "/wakeword"), "esperar a palavra de ativação antes de ouvir", _wake, "Modo", "on|off",
            lambda: (("on", "ativar"), ("off", "desativar"))),
    Command(("/offline",), "bloquear ferramentas que usam internet", _offline(True), "Modo", phrases=("modo offline", "ativar modo offline")),
    Command(("/online",), "liberar pesquisa, mapas, clima e Gemini", _offline(False), "Modo", phrases=("modo online", "desativar modo offline")),
    Command(("/gemini",), "o que fazer quando eu não souber responder", _gemini, "Modo", "auto|perguntar|off",
            lambda: list(config.GEMINI_MODES.items())),
    Command(("/local",), "onde você está, para buscas por perto e rotas", _place, "Modo", "endereço|auto|apagar",
            lambda: (("auto", "detectar pelas redes Wi-Fi"), ("apagar", "esquecer o local e a permissão")),
            pattern=r"meu (?:endere[cç]o|local) (?:[eé]|agora [eé]) (.+)"),
    Command(("/modelo", "/model"), "ver ou trocar o modelo de IA", _model, "Aparência e modelo", "[nome]",
            _model_names,
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar) (?:o |de )?modelo para (?:o )?(\S+)"),
    Command(("/desempenho", "/cpu"), "quanto da CPU o modelo pode usar", _performance, "Aparência e modelo", "[perfil]",
            lambda: [(name, text) for name, (_, text) in config.CPU_PROFILES.items()]),
    Command(("/tema", "/theme"), "ver ou trocar as cores", _theme, "Aparência e modelo", "[nome]",
            lambda: [(name, p.label) for name, p in theme.PALETTES.items()],
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar|que) (?:o )?tema para (?:o )?(.+)"),
    Command(("/nome", "/name"), "ver ou trocar o nome do assistente", _name, "Aparência e modelo", "[nome]",
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar|que) (?:o )?(?:seu nome|nome do assistente) para (.+)"),
    Command(("/copiar", "/copy"), "copiar a última resposta", _copy, "Conversa", phrases=("copie a resposta", "copia a resposta", "copiar a resposta")),
    Command(("/salvar", "/export"), "salvar a conversa em Markdown", _export, "Conversa", "[arquivo]"),
    Command(("/doc", "/documento"), "ver ou fechar o documento ativo", _document, "Conversa", "[limpar]", lambda: (("limpar", "fechar documento"),)),
    Command(("/compact", "/compactar"), "resumir o que já foi conversado", _compact, "Conversa", phrases=("compactar contexto",)),
    Command(("/limpar", "/clear", "/reset"), "começar uma conversa nova", _reset, "Conversa", phrases=("limpar conversa", "nova conversa")),
    Command(("/status",), "computador, modelo e uso do contexto", _status, "Informações"),
    Command(("/skills",), "listar o que o assistente sabe fazer", _skills, "Informações",
            phrases=("liste suas skills", "lista suas skills", "listar skills", "quais sao suas skills", "quais skills voce tem",
                     "o que voce pode fazer", "o que voce sabe fazer")),
    Command(("/ajuda", "/help"), "esta lista", _help, "Informações"),
    Command(("/sair", "/exit", "/quit"), "encerrar", lambda _: None, "Informações"),
)

EXIT_WORDS = frozenset({"sair", "encerrar", "tchau", "fechar", "exit", "quit", "/sair", "/exit", "/quit"})


def find_command(name: str) -> Optional[Command]:
    """Localiza um comando por qualquer um dos seus nomes."""
    wanted = normalize_input(name)
    return next((c for c in COMMANDS if wanted in map(normalize_input, c.names)), None)


def is_exit(text: str) -> bool:
    """Indica se o usuário pediu para encerrar."""
    return normalize_input(text).strip(" .!") in EXIT_WORDS


def handle_command(text: str) -> bool:
    """
    Executa o texto se ele for um comando interno.

    Returns:
        bool: True se foi tratado aqui (inclusive comando desconhecido), False se deve ir ao agente.
    """
    spoken = normalize_input(text).strip(" .!?")
    by_phrase = next((c for c in COMMANDS if spoken in c.phrases), None)
    if by_phrase:
        by_phrase.run("")
        return True

    for command in COMMANDS:
        asked = command.pattern and re.fullmatch(command.pattern, text.strip(" .!"), re.IGNORECASE)
        if asked:
            command.run(asked[1])
            return True

    # '/home/...' é um caminho, não um comando
    match = re.fullmatch(r"(/[^\s/]+)(?:\s+(.*))?", text.strip(), re.DOTALL)
    if not match or (Path(match[1]).exists() and not find_command(match[1])):
        return False
    command = find_command(match[1])
    if command:
        command.run((match[2] or "").strip())
        return True
    close = difflib.get_close_matches(match[1], [n for c in COMMANDS for n in c.names], n=1)
    notice(f"Comando '{match[1]}' não existe." + (f" Você quis dizer {close[0]}?" if close else " Veja /ajuda."), "warn", "·")
    return True
