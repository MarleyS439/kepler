"""Comandos de modo, modelo local, desempenho e transcrição."""

import time
from typing import Callable, List, Tuple

import requests
from rich.text import Text

from actions.intent_router import normalize_input
from memory.fast_cache import fast_cache
from skills.maps import location
from skills.registry import registry
from ui import events, i18n
from ui.render import activity
from core import settings

from . import _runtime as rt


def _set_mode(mode: str) -> Callable[[str], None]:
    def run(_: str) -> None:
        rt.notice(rt.config.set_mode(mode))

    return run


def _offline(enabled: bool) -> Callable[[str], None]:
    def run(_: str) -> None:
        rt.notice(rt.config.set_offline_mode(enabled))
        fast_cache.clear()

    return run


def _wake(arg: str) -> None:
    enabled = normalize_input(arg) not in ("off", "desligar", "nao", "0", "disable", "disabled", "no", "false")
    rt.notice(rt.config.set_wakeword(enabled))


def _thinking(arg: str) -> None:
    """Liga ou desliga o raciocínio antes da resposta; sem argumento, diz como está."""
    word = normalize_input(arg)
    if word in ("mostrar", "exibir", "ver", "ocultar", "esconder", "show", "display", "view", "hide"):
        rt.config.set_show_reasoning(word in ("mostrar", "exibir", "ver", "show", "display", "view"))
        rt.notice("O raciocínio aparece em cinza antes da resposta." if rt.config.SHOW_REASONING
               else "O raciocínio fica oculto: só aparece quanto tempo o modelo pensou.")
        return
    if word.startswith(("desativ", "deslig", "disab")) or word in ("off", "nao", "0", "no", "false"):
        rt.config.set_thinking(False)
    elif word.startswith(("ativ", "lig", "enab")) or word in ("on", "sim", "1", "yes", "true"):
        rt.config.set_thinking(True)
    elif word:
        rt.notice("Use /thinking on, /thinking off, /thinking show ou /thinking hide.", "warn", "·")
        return
    supported = rt.llm.supports_thinking()
    if not rt.config.THINKING:
        rt.notice("Raciocínio desligado: as respostas começam logo." + ("" if supported else f" O modelo atual ({rt.config.OLLAMA_MODEL}) nem tem esse modo."))
    elif supported:
        rt.notice("Raciocínio ligado: o modelo pensa antes de responder. Acerta mais em problemas difíceis, mas cada resposta "
               "pode levar de dezenas de segundos a minutos na CPU.")
    else:
        rt.notice(f"Raciocínio ligado, mas o modelo atual ({rt.config.OLLAMA_MODEL}) não tem esse modo; vale quando você usar "
               "um modelo que tenha. Veja com /model.", "warn", "·")


def _code(arg: str) -> None:
    """Liga ou desliga o modo kepler-code (programação no terminal); sem argumento, mostra o estado."""
    word = normalize_input(arg)
    if word.startswith(("desativ", "deslig", "disab")) or word in ("off", "nao", "0", "no", "false"):
        rt.config.set_code_mode(False)
    elif word.startswith(("ativ", "lig", "enab")) or word in ("on", "sim", "1", "yes", "true"):
        rt.config.set_code_mode(True)
    elif word:
        rt.notice("Use /code on ou /code off.", "warn", "·")
        return
    rt.notice(
        f"Modo kepler-code ligado · workspace {rt.config.active_workspace()} · aprovação: {rt.config.CODE_APPROVAL} · motor: {rt.config.active_engine()}."
        if rt.config.CODE_MODE
        else "Modo kepler-code desligado."
    )


def _approval(arg: str) -> None:
    """Define a política de aprovação do Kepler Code: ask, auto-edit ou plan."""
    if not arg.strip():
        rt.notice(
            f"Política de aprovação atual: {rt.config.CODE_APPROVAL}. "
            "Opções: /approval ask | auto-edit | plan.",
            "dim2",
            "·",
        )
        return
    try:
        rt.notice(rt.config.set_code_approval(arg))
    except ValueError as exc:
        rt.notice(str(exc), "warn", "·")


def _engine(arg: str) -> None:
    """Alterna o motor entre Kepler Python (offline/leve) e Antigravity SDK."""
    word = normalize_input(arg)
    if not word:
        rt.notice(
            f"Motor ativo: {rt.config.active_engine()} (padrão GUI: {rt.config.ENGINE}). "
            "Troque com /engine kepler ou /engine antigravity.",
            "dim2",
            "·",
        )
        return
    if word in ("python", "padrao", "default", "local"):
        word = "kepler"
    elif word in ("sdk", "ag", "agy"):
        word = "antigravity"
    if rt.config.CODE_MODE:
        try:
            rt.notice(rt.config.set_code_engine_override(word))
        except ValueError as exc:
            rt.notice(str(exc), "warn", "·")
        return
    if word not in ("kepler", "antigravity"):
        rt.notice("Use /engine kepler ou /engine antigravity.", "warn", "·")
        return
    rt.config.set_engine(word)
    rt.notice(f"Motor alterado para {word}.")


def _diff(_: str) -> None:
    """Mostra o status e diff resumido do repositório no workspace atual."""
    from core.code_tools import git_diff_summary

    summary = git_diff_summary(rt.config.active_workspace())
    rt.console.print()
    for line in summary.splitlines():
        rt.console.print(Text(f"  {line}", "dim2"))


def _undo(_: str) -> None:
    """Desfaz a última edição de arquivo feita no Kepler Code."""
    from core.code_tools import undo_last_edit

    msg = undo_last_edit(rt.config.active_workspace())
    style = "error" if msg.startswith("Erro") else ("dim2" if "Nenhuma" in msg else "ok")
    rt.notice(msg, style)


def _workspace(arg: str) -> None:
    """Mostra ou altera o diretório de trabalho do Kepler Code."""
    if not arg.strip():
        rt.notice(f"Workspace atual: {rt.config.active_workspace()}", "dim2", "·")
        return
    try:
        rt.notice(rt.config.set_code_workspace(arg))
    except FileNotFoundError as exc:
        rt.notice(str(exc), "error", "✗")


def _model_names() -> List[Tuple[str, str]]:
    """Modelos e tamanhos para o autocompletar, sem consultar o Ollama a cada tecla."""
    package = rt.package()
    cache = package._models_cache
    if time.monotonic() - cache[0] > 15 or not cache[1]:
        cache = (time.monotonic(), rt.config.get_model_sizes())
        package._models_cache = cache
    return [
        (name, i18n.localized(
            f"{size:.1f} GB{' · em uso' if name == rt.config.OLLAMA_MODEL else ''}".replace(".", ",", 1),
            f"{size:.1f} GB{' · in use' if name == rt.config.OLLAMA_MODEL else ''}",
        ))
        for name, size in cache[1].items()
    ]


def _llamafile_choices() -> List[Tuple[str, str]]:
    """Opções de autocompletar para /llamafile."""
    from core import llamafile

    items: List[Tuple[str, str]] = [
        ("start", "iniciar o servidor llamafile agora"),
        ("stop", "parar o servidor llamafile gerenciado"),
        ("ollama", "voltar o motor local para o Ollama"),
    ]
    for entry in llamafile.discover_files(rt.config.LLAMAFILE_PATH):
        items.append((entry["path"], f"{entry['name']} ({entry['size']})"))
    return items


def _llamafile(arg: str) -> None:
    """Configura, ativa ou gerencia o motor local llamafile."""
    from core import llamafile

    raw = (arg or "").strip()
    low = normalize_input(raw)
    if not raw or low == "status":
        st = llamafile.manager.status()
        active = rt.config.LOCAL_BACKEND == "llamafile"
        state_lbl = "ativo" if st["running"] else "parado"
        rt.notice(
            f"Motor local: {'llamafile' if active else 'Ollama'} · servidor {state_lbl} ({st['url']})"
            + (f" · arquivo: {st['path']}" if st["path"] else ""),
            "ok" if active and st["running"] else "dim2",
            "●" if active else "·",
        )
        found = llamafile.discover_files(rt.config.LLAMAFILE_PATH)
        if found:
            for item in found:
                mark = "●" if item["path"] == rt.config.LLAMAFILE_PATH else "○"
                rt.console.print(Text(f"  {mark} {item['name']:<32}", "accent" if mark == "●" else "") + Text(f"{item['size']} · {item['path']}", "dim2"))
        else:
            rt.console.print(Text("  Use /llamafile <caminho-do-arquivo.llamafile> ou /llamafile http://127.0.0.1:8080", "dim2"))
        return

    if low in ("ollama", "off", "desligar", "disable"):
        rt.notice(rt.config.set_local_backend("ollama"))
        fast_cache.clear()
        rt.llm.warmup_async()
        return

    if low in ("stop", "parar"):
        llamafile.manager.stop()
        rt.notice("Servidor llamafile gerenciado encerrado.")
        return

    if low in ("on", "start", "iniciar", "ativar"):
        rt.config.set_local_backend("llamafile")
        if rt.config.BRAIN != "local":
            rt.config.set_brain("local")
        fast_cache.clear()
        activity.start("Iniciando llamafile")
        try:
            url = llamafile.manager.ensure_running()
            rt.notice(f"llamafile ativo em {url} ({llamafile.manager.model_label()}).")
        except rt.llm.LLMError as exc:
            rt.notice(str(exc), "error", "✗")
        finally:
            activity.stop()
        return

    if raw.startswith(("http://", "https://")) or low.startswith("url "):
        target_url = raw.split(None, 1)[1].strip() if low.startswith("url ") else raw
        rt.config.set_llamafile_url(target_url)
        rt.config.set_local_backend("llamafile")
        if rt.config.BRAIN != "local":
            rt.config.set_brain("local")
        fast_cache.clear()
        rt.notice(f"Motor local: llamafile via servidor externo ({rt.config.LLAMAFILE_URL}).")
        return

    try:
        msg = rt.config.set_llamafile_path(raw)
    except FileNotFoundError as exc:
        rt.notice(str(exc), "error", "✗")
        return
    rt.config.set_local_backend("llamafile")
    if rt.config.BRAIN != "local":
        rt.config.set_brain("local")
    fast_cache.clear()
    rt.llm.warmup_async()
    rt.notice(f"{msg} (motor local alternado para llamafile; iniciando em segundo plano)")


def _model(arg: str) -> None:
    if not arg:
        if rt.config.LOCAL_BACKEND == "llamafile":
            _llamafile("")
            return
        models = _model_names()
        if not models:
            rt.notice("O Ollama não está respondendo. Inicie com: sudo systemctl start ollama", "error", "✗")
            return
        for name, detail in models:
            active = name == rt.config.OLLAMA_MODEL
            rt.console.print(Text(f"  {'●' if active else '○'} {name:<24}", "accent" if active else "") + Text(i18n.pick(detail), "dim2"))
        shortcut = "" if events.active() else "Ctrl+O abre a lista na barra. "
        rt.console.print(Text(f"  {shortcut}Modelos menores usam menos memória e CPU.", "dim2"))
        return
    previous = rt.config.OLLAMA_MODEL
    message = rt.config.set_model(arg)
    if rt.config.OLLAMA_MODEL == previous and not previous.lower().startswith(arg.lower()):
        rt.notice(message, "error", "✗")
        return
    switched_provider = False
    if rt.config.LOCAL_BACKEND != "ollama":
        rt.config.set_local_backend("ollama")
    if rt.config.BRAIN != "local":
        rt.config.set_brain("local")
        switched_provider = True
    settings.save(model=rt.config.OLLAMA_MODEL)
    fast_cache.clear()
    rt.llm.warmup_async()
    extra = " · provedor alterado para Local (Ollama)" if switched_provider else ""
    rt.notice(f"{message}{extra} (carregando em segundo plano)")


def _performance(arg: str) -> None:
    name = normalize_input(arg)
    name = {"economic": "economico", "balanced": "equilibrado", "maximum": "maximo", "max": "maximo"}.get(name, name)
    if name in rt.config.CPU_PROFILES:
        rt.notice(rt.config.set_cpu_profile(name))
        rt.llm.warmup_async()
        return
    if arg:
        rt.notice(f"Perfil '{arg}' não existe.", "error", "✗")
    for profile, (threads, text) in rt.config.CPU_PROFILES.items():
        active = profile == rt.config.CPU_PROFILE
        rt.console.print(Text(f"  {'●' if active else '○'} {profile:<12}", "accent" if active else "") + Text(f"{threads} núcleos · {text}", "dim2"))


def _place(arg: str) -> None:
    choice = normalize_input(arg)
    saved = location.saved_place()
    if choice in ("apagar", "limpar", "esquecer", "forget", "delete", "clear", "remove"):
        location.forget()
        rt.notice("Apaguei seu local e a permissão para detectá-lo.")
        return
    if not arg:
        rt.notice(f"Seu local: {saved.name}." if saved else "Nenhum local salvo. Use /location <endereço> ou /location auto.", "dim2", "·")
        return
    if rt.config.OFFLINE_MODE:
        rt.notice("Preciso da internet para isso. Use /online.", "warn", "·")
        return
    activity.start("Localizando")
    try:
        if choice in ("auto", "detectar", "detect"):
            location.save_place(None)
            location.detect()
            message = registry.execute("maps", action="where")
        else:
            place = registry.get("maps").geocode(arg)
            location.save_place(place)
            message = f"Local salvo: {place.name}."
    except location.LocationError as exc:
        activity.stop()
        rt.notice(str(exc), "error", "✗")
        return
    except requests.exceptions.RequestException:
        activity.stop()
        rt.notice("O serviço de mapas não respondeu. Tente de novo em instantes.", "error", "✗")
        return
    finally:
        activity.stop()
    fast_cache.clear()
    rt.notice(message)


def _transcription(arg: str) -> None:
    name = normalize_input(arg)
    if name in rt.config.WHISPER_MODELS:
        rt.notice(rt.config.set_whisper_model(name))
        return
    for model, text in rt.config.WHISPER_MODELS.items():
        active = model == rt.config.WHISPER_MODEL_SIZE
        rt.console.print(Text(f"  {'●' if active else '○'} {model:<8}", "accent" if active else "") + Text(text, "dim2"))
