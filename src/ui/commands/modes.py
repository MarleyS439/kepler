"""Comandos de modo, modelo local, desempenho e transcrição."""

import time
from typing import Callable, List, Tuple

import requests
from rich.text import Text

from actions.intent_router import normalize_input
from memory.fast_cache import fast_cache
from skills.maps import location
from skills.registry import registry
from ui import events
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


def _offline(enabled: bool) -> Callable[[str], None]:
    def run(_: str) -> None:
        rt.notice(rt.config.set_offline_mode(enabled))
        fast_cache.clear()

    return run


def _wake(arg: str) -> None:
    enabled = normalize_input(arg) not in ("off", "desligar", "nao", "0")
    rt.notice(rt.config.set_wakeword(enabled))


def _thinking(arg: str) -> None:
    """Liga ou desliga o raciocínio antes da resposta; sem argumento, diz como está."""
    word = normalize_input(arg)
    if word in ("mostrar", "exibir", "ver", "ocultar", "esconder"):
        rt.config.set_show_reasoning(word in ("mostrar", "exibir", "ver"))
        rt.notice("O raciocínio aparece em cinza antes da resposta." if rt.config.SHOW_REASONING
               else "O raciocínio fica oculto: só aparece quanto tempo o modelo pensou.")
        return
    if word.startswith(("desativ", "deslig")) or word in ("off", "nao", "0"):
        rt.config.set_thinking(False)
    elif word.startswith(("ativ", "lig")) or word in ("on", "sim", "1"):
        rt.config.set_thinking(True)
    elif word:
        rt.notice("Use /pensar on, /pensar off, /pensar mostrar ou /pensar ocultar.", "warn", "·")
        return
    supported = rt.llm.supports_thinking()
    if not rt.config.THINKING:
        rt.notice("Raciocínio desligado: as respostas começam logo." + ("" if supported else f" O modelo atual ({rt.config.OLLAMA_MODEL}) nem tem esse modo."))
    elif supported:
        rt.notice("Raciocínio ligado: o modelo pensa antes de responder. Acerta mais em problemas difíceis, mas cada resposta "
               "pode levar de dezenas de segundos a minutos na CPU.")
    else:
        rt.notice(f"Raciocínio ligado, mas o modelo atual ({rt.config.OLLAMA_MODEL}) não tem esse modo; vale quando você usar "
               "um modelo que tenha. Veja com /modelo.", "warn", "·")


def _preview(arg: str) -> None:
    """Liga ou desliga o preview de sites ao passar o mouse sobre links na conversa (só na janela)."""
    word = normalize_input(arg)
    if word.startswith(("desativ", "deslig")) or word in ("off", "nao", "não", "0"):
        rt.config.set_link_preview(False)
    elif word.startswith(("ativ", "lig")) or word in ("on", "sim", "1"):
        rt.config.set_link_preview(True)
    elif word:
        rt.notice("Use /preview on ou /preview off.", "warn", "·")
        return
    rt.notice("Preview de sites ligado: na janela, passe o mouse sobre um link para ver o título e a descrição." if rt.config.LINK_PREVIEW
           else "Preview de sites desligado.")


def _model_names() -> List[Tuple[str, str]]:
    """Modelos e tamanhos para o autocompletar, sem consultar o Ollama a cada tecla."""
    package = rt.package()
    cache = package._models_cache
    if time.monotonic() - cache[0] > 15 or not cache[1]:
        cache = (time.monotonic(), rt.config.get_model_sizes())
        package._models_cache = cache
    return [
        (name, f"{size:.1f} GB{' · em uso' if name == rt.config.OLLAMA_MODEL else ''}".replace(".", ",", 1))
        for name, size in cache[1].items()
    ]


def _model(arg: str) -> None:
    if not arg:
        models = _model_names()
        if not models:
            rt.notice("O Ollama não está respondendo. Inicie com: sudo systemctl start ollama", "error", "✗")
            return
        for name, detail in models:
            active = name == rt.config.OLLAMA_MODEL
            rt.console.print(Text(f"  {'●' if active else '○'} {name:<24}", "accent" if active else "") + Text(detail, "dim2"))
        shortcut = "" if events.active() else "Ctrl+O abre a lista na barra. "
        rt.console.print(Text(f"  {shortcut}Modelos menores usam menos memória e CPU.", "dim2"))
        return
    previous = rt.config.OLLAMA_MODEL
    message = rt.config.set_model(arg)
    if rt.config.OLLAMA_MODEL == previous and not previous.lower().startswith(arg.lower()):
        rt.notice(message, "error", "✗")
        return
    settings.save(model=rt.config.OLLAMA_MODEL)
    fast_cache.clear()
    rt.llm.warmup_async()
    rt.notice(f"{message} (carregando em segundo plano)")


def _performance(arg: str) -> None:
    name = normalize_input(arg)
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
    if choice in ("apagar", "limpar", "esquecer"):
        location.forget()
        rt.notice("Apaguei seu local e a permissão para detectá-lo.")
        return
    if not arg:
        rt.notice(f"Seu local: {saved.name}." if saved else "Nenhum local salvo. Use /local <endereço> ou /local auto.", "dim2", "·")
        return
    if rt.config.OFFLINE_MODE:
        rt.notice("Preciso da internet para isso. Use /online.", "warn", "·")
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
