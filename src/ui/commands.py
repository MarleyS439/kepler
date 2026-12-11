"""
Comandos internos ('/...'): fonte única para execução, autocompletar e ajuda.
"""

import difflib
import re
import subprocess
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
from core import feedback, llm, settings, version
from memory import conversations, preferences
from memory.active_context import active_context
from memory.fast_cache import fast_cache
from memory.memory import HISTORY, compact_history, get_history_token_estimate, reset_history
from skills import guardrails, policy
from skills.maps import location
from skills.nextcloud import client as nextcloud
from skills.nextcloud.skill import choose as choose_list
from skills.registry import registry
from ui import events, render, theme
from ui.live import screen
from ui.render import activity, notice
from ui.theme import console

EXPORT_DIR = BASE_DIR / "conversas"
# Arquivos criados por /salvar na conversa atual
_saved_copies: List[Path] = []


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


def _brain(arg: str) -> None:
    """Escolhe quem responde: o modelo local ou um serviço na nuvem com a sua chave."""
    from core import cloud, llm

    words = arg.split()
    if not words:
        for name in ("local", *cloud.PROVIDERS):
            info = cloud.PROVIDERS.get(name)
            active = name == (cloud.active() or "local")
            title = f"Local ({config.OLLAMA_MODEL})" if name == "local" else f"{info.label} ({cloud.model(name)})"
            source = {"env": f"chave em {info.env}", "wallet": "chave no KWallet"}.get(cloud.key_source(name), "") if info else ""
            detail = ("no computador, de graça e privado" if name == "local" else
                      ("sem chave: /chave " + name + " <chave>") if not cloud.key(name) else
                      f"{source} ({cloud.key_hint(name)}), " + ("cota gratuita do Google" if info.free else "pago, na sua conta da " + info.company))
            if info and cloud.paused(name):
                detail += f" · falhou há pouco: {cloud.paused(name)}"
            console.print(Text(f"  {'●' if active else '○'} {title:<34}", "accent" if active else "") + Text(detail, "dim2"))
        return
    if normalize_input(words[0]) in ("local", "ollama"):
        config.set_brain("local")
        llm.warmup_async()
        notice(f"Respondendo com o modelo local ({config.OLLAMA_MODEL}).")
        return
    info = cloud.provider(words[0])
    if not info:
        notice("Use /cerebro local, gemini, claude ou gpt (e, se quiser, o modelo).", "warn", "·")
        return
    if not cloud.key(info.name):
        notice(f"Falta a chave do {info.label}: /chave {info.name} <chave>, ou em Configurações → Quem responde. Crie em {info.keys_url}.", "warn", "·")
        return
    config.set_brain(info.name, words[1] if len(words) > 1 else "")
    # Escolher de novo é pedir para tentar já, sem esperar a pausa depois de uma falha
    cloud.resume(info.name)
    llm.warmup_async()
    cost = "dentro da cota gratuita do Google" if info.free else f"cada mensagem é cobrada na sua conta da {info.company}"
    notice(f"Respondendo com {cloud.label(info.name)} ({cost}). O modelo local fica de reserva. "
           f"{'' if not config.OFFLINE_MODE else 'Com o modo offline ligado, continua o local. '}"
           "As conversas passam a ir para o serviço; para voltar: /cerebro local.")


def _key(arg: str) -> None:
    """Guarda (no KWallet) ou apaga a chave de API de um serviço na nuvem."""
    from core import cloud
    from core.wallet import WalletError
    from ui import prompt

    words = arg.split()
    info = cloud.provider(words[0]) if words else None
    if not info or len(words) != 2:
        notice("Use /chave gemini|claude|gpt <chave>, ou /chave <serviço> sair.", "warn", "·")
        return
    if normalize_input(words[1]) in ("sair", "apagar", "remover", "off"):
        notice(f"Apaguei a chave do {info.label} do KWallet." if cloud.disconnect(info.name) else f"Não havia chave do {info.label} no KWallet.")
        return
    # A chave não fica no histórico das setas nem no arquivo dele
    prompt.forget_secret(words[1])
    try:
        chosen = cloud.connect(info.name, words[1])
    except (cloud.CloudError, WalletError) as exc:
        notice(f"Não salvei: {exc}.", "error", "✗")
        return
    notice(f"Chave do {info.label} conferida e guardada no KWallet ({cloud.key_hint(info.name)}). Modelo: {chosen}. "
           f"Para usar: /cerebro {info.name}.")


def _mcp(arg: str) -> None:
    """Servidores MCP: estado, recarregar, editar o mcp.json e guardar segredos no KWallet."""
    from core.wallet import WalletError, write as wallet_write
    from skills.mcp import client, skill as mcp
    from ui import prompt

    words = arg.split()
    first = normalize_input(words[0]) if words else ""
    if first == "segredo":
        if len(words) != 3:
            notice("Use /mcp segredo <nome> <valor>; no mcp.json, escreva \"kwallet:<nome>\" no lugar do valor.", "warn", "·")
            return
        prompt.forget_secret(words[2])
        try:
            wallet_write(client.secret_entry(words[1]), words[2])
        except WalletError as exc:
            notice(f"Não salvei: {exc}.", "error", "✗")
            return
        notice(f"Segredo '{words[1]}' guardado no KWallet. Use \"kwallet:{words[1]}\" no mcp.json e depois /mcp recarregar.")
        return
    if first == "editar":
        path = client.ensure_config()
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        notice(f"Abri {path}. Depois de salvar, use /mcp recarregar.")
        return
    if first in ("recarregar", "reload", "reiniciar"):
        activity.start("Conectando aos servidores MCP")
        try:
            mcp.reload()
        finally:
            activity.stop()
    elif first:
        notice("Use /mcp, /mcp recarregar, /mcp editar ou /mcp segredo <nome> <valor>.", "warn", "·")
        return
    if mcp.config_error:
        notice(f"Não li os servidores: {mcp.config_error}.", "error", "✗")
    servers = mcp.servers()
    if not servers:
        notice(f"Nenhum servidor MCP configurado. Use /mcp editar para abrir {client.CONFIG_FILE} (mesmo formato do Claude Desktop).", "warn", "·")
        return
    for server in servers:
        if server.connection:
            tools = ", ".join(tool["name"] for tool in server.tools[:8]) + ("…" if len(server.tools) > 8 else "")
            console.print(Text(f"  ● {server.label:<20}", "accent") + Text(f"{len(server.tools)} ferramentas: {tools}", "dim2"))
        else:
            console.print(Text(f"  ○ {server.label:<20}", "warn") + Text(server.error or "conectando…", "dim2"))


def _images(arg: str) -> None:
    """Mostra por onde as imagens são geradas, configura a Cloudflare ou volta ao Pollinations."""
    from skills.image import providers

    words = arg.split()
    if words and normalize_input(words[0]) == "cloudflare":
        if len(words) != 3:
            notice("Use /imagens cloudflare <ID da conta> <token>. O passo a passo está no README, em Gerar imagens.", "warn", "·")
            return
        account, token = words[1].lower(), words[2]
        from ui import prompt

        # O token não fica no histórico das setas nem no arquivo dele
        prompt.forget_secret(token)
        problem = providers.verify(account, token)
        if problem:
            notice(f"Não salvei: {problem}.", "error", "✗")
            return
        from core.wallet import WalletError

        try:
            providers.save_credentials(account, token)
        except WalletError as exc:
            notice(f"Não salvei: {exc}. Sem o KWallet, use as variáveis CLOUDFLARE_ACCOUNT_ID e CLOUDFLARE_API_TOKEN.", "error", "✗")
            return
        notice("Cloudflare configurada no KWallet. As imagens passam a sair do FLUX.1, de graça até a cota do dia.")
    elif words and normalize_input(words[0]) in ("sair", "off", "remover", "apagar"):
        notice("Apaguei a conta da Cloudflare. As imagens voltam a sair do Pollinations." if providers.forget_credentials()
               else "Não havia conta da Cloudflare configurada.")
    elif not words:
        keys = providers.credentials()
        if keys:
            quota = providers.quota()
            notice(f"Gerando pela Cloudflare (FLUX.1, conta …{keys[0][-4:]}); o Pollinations fica de reserva. Para remover: /imagens sair.")
            if quota:
                notice(providers.describe(quota), "warn" if quota.percent >= 80 else "ok", "·")
        else:
            notice("Gerando pelo Pollinations, sem conta (uma imagem a cada 45 s, até 768×768, com a marca dele). Para mais qualidade, de graça: "
                   "/imagens cloudflare <ID da conta> <token>.", "warn", "·")
    else:
        notice("Use /imagens, /imagens cloudflare <ID da conta> <token> ou /imagens sair.", "warn", "·")


def _eyes(arg: str) -> None:
    """Liga, desliga ou mostra os olhos (webcam)."""
    from eyes.manager import EyesError, eyes
    from skills.eyes import skill as eyes_skill

    word = normalize_input(arg)
    if eyes.stopped_listener is None:
        eyes.stopped_listener = lambda reason: notice(reason, "warn", "·")
    try:
        if word.startswith(("desativ", "deslig", "fech")) or word in ("off", "nao", "0"):
            notice(eyes_skill.stop())
        elif word.startswith(("ativ", "lig", "abr")) or word in ("on", "sim", "1"):
            activity.start("Abrindo os olhos")
            try:
                answer = eyes_skill.start()
            finally:
                activity.stop()
            notice(answer)
        elif not word or word == "status":
            state = eyes.summary()
            if not state["on"]:
                notice(state.get("error") or "Olhos desligados. Ligue com /eyes on.", "warn" if state.get("error") else "ok", "·")
            else:
                stats = state.get("stats") or {}
                usage = f" Usando {stats['cpu_percent']:g}% de um núcleo e {stats['memory_mb']} MB." if stats else ""
                notice(f"Olhos ligados. {eyes_skill.look()}{usage}")
        else:
            notice("Use /eyes on, /eyes off ou /eyes.", "warn", "·")
    except EyesError as exc:
        notice(str(exc), "error", "✗")


def _ktasks(arg: str) -> None:
    """Liga ou desliga a integração com o KTasks; sem argumento, diz como está."""
    from skills.ktasks import store

    word = normalize_input(arg)
    if word.startswith(("desativ", "deslig")) or word in ("off", "nao", "0"):
        config.set_ktasks(False)
        fast_cache.clear()
        notice("Integração com o KTasks desligada. Tarefas voltam a ir para o Nextcloud, se conectado, ou para as notas.")
        return
    if word.startswith(("ativ", "lig")) or word in ("on", "sim", "1"):
        if not store.installed():
            notice(f"Não achei os dados do KTasks em {store.database_path()}. Abra o KTasks uma vez e tente de novo.", "warn", "·")
            return
        config.set_ktasks(True)
        fast_cache.clear()
    elif word:
        notice("Use /ktasks on ou /ktasks off.", "warn", "·")
        return
    if not config.KTASKS:
        found = "" if store.installed() else " (e o KTasks não foi encontrado neste computador)"
        notice(f"Integração com o KTasks desligada{found}. Ligue com /ktasks on.")
        return
    notice("Integração com o KTasks ligada: pergunte \"como está meu dia?\", \"minha rotina de hoje\", \"minhas tarefas\" "
           "ou peça \"crie a tarefa pagar boleto amanhã às 9h\". O diário fica de fora.")


def _thinking(arg: str) -> None:
    """Liga ou desliga o raciocínio antes da resposta; sem argumento, diz como está."""
    word = normalize_input(arg)
    if word in ("mostrar", "exibir", "ver", "ocultar", "esconder"):
        config.set_show_reasoning(word in ("mostrar", "exibir", "ver"))
        notice("O raciocínio aparece em cinza antes da resposta." if config.SHOW_REASONING
               else "O raciocínio fica oculto: só aparece quanto tempo o modelo pensou.")
        return
    if word.startswith(("desativ", "deslig")) or word in ("off", "nao", "0"):
        config.set_thinking(False)
    elif word.startswith(("ativ", "lig")) or word in ("on", "sim", "1"):
        config.set_thinking(True)
    elif word:
        notice("Use /pensar on, /pensar off, /pensar mostrar ou /pensar ocultar.", "warn", "·")
        return
    supported = llm.supports_thinking()
    if not config.THINKING:
        notice("Raciocínio desligado: as respostas começam logo." + ("" if supported else f" O modelo atual ({config.OLLAMA_MODEL}) nem tem esse modo."))
    elif supported:
        notice("Raciocínio ligado: o modelo pensa antes de responder. Acerta mais em problemas difíceis, mas cada resposta "
               "pode levar de dezenas de segundos a minutos na CPU.")
    else:
        notice(f"Raciocínio ligado, mas o modelo atual ({config.OLLAMA_MODEL}) não tem esse modo; vale quando você usar "
               "um modelo que tenha. Veja com /modelo.", "warn", "·")


def _preview(arg: str) -> None:
    """Liga ou desliga o preview de sites ao passar o mouse sobre links na conversa (só na janela)."""
    word = normalize_input(arg)
    if word.startswith(("desativ", "deslig")) or word in ("off", "nao", "não", "0"):
        config.set_link_preview(False)
    elif word.startswith(("ativ", "lig")) or word in ("on", "sim", "1"):
        config.set_link_preview(True)
    elif word:
        notice("Use /preview on ou /preview off.", "warn", "·")
        return
    notice("Preview de sites ligado: na janela, passe o mouse sobre um link para ver o título e a descrição." if config.LINK_PREVIEW
           else "Preview de sites desligado.")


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
        shortcut = "" if events.active() else "Ctrl+O abre a lista na barra. "
        console.print(Text(f"  {shortcut}Modelos menores usam menos memória e CPU.", "dim2"))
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


def _nextcloud(arg: str) -> None:
    account = nextcloud.load_account()
    word, _, value = arg.partition(" ")
    choice = normalize_input(word)
    if choice in ("sair", "desconectar", "apagar"):
        if not account:
            notice("Nenhum Nextcloud conectado.", "dim2", "·")
        elif nextcloud.disconnect(account):
            notice("Nextcloud desconectado, e a senha do assistente foi revogada.")
        else:
            notice("Apaguei a conta daqui, mas não consegui revogar a senha. Revogue em Configurações → Segurança, no Nextcloud.", "warn", "·")
        return
    if config.OFFLINE_MODE:
        notice("Preciso da internet para isso. Use /online.", "warn", "·")
        return
    try:
        if not account or (arg and choice not in ("tarefas", "agenda")):
            account = _connect_nextcloud(arg)
        activity.start("Consultando o Nextcloud")
        collections = nextcloud.Client(account).collections()
        if choice in ("tarefas", "agenda") and value.strip():
            chosen = choose_list(collections, choice == "tarefas", value.strip(), "")
            setattr(account, choice, chosen.path)
            nextcloud.save_account(account)
    except nextcloud.NextcloudError as exc:
        activity.stop()
        notice(str(exc), "error", "✗")
        return
    finally:
        activity.stop()
    notice(f"Conectado a {account.server}")
    for tasks, title, default in ((True, "Tarefas", account.tasks), (False, "Agenda", account.agenda)):
        usable = [c for c in collections if (c.tasks if tasks else c.events) and c.writable]
        active = choose_list(collections, tasks, "", default) if usable else None
        for index, item in enumerate(usable):
            console.print(Text(f"  {title if not index else '':<9}", "dim2") + Text(f"{'●' if item is active else '○'} {item.name}", "accent" if item is active else ""))
    console.print(Text("  Troque com /nextcloud tarefas <lista> ou /nextcloud agenda <calendário>.", "dim2"))


def _connect_nextcloud(address: str) -> "nextcloud.Account":
    """Conecta a conta: o usuário autoriza no navegador, e a senha dele não passa por aqui."""
    address = address or nextcloud.desktop_server()
    if not address:
        raise nextcloud.NextcloudError("Informe o endereço: /nextcloud https://nuvem.exemplo.com")
    server = nextcloud.clean_server(address)
    activity.start(f"Falando com {server}")
    try:
        page, endpoint, token = nextcloud.start_login(server)
    finally:
        activity.stop()
    notice(f"Autorize o acesso no navegador, em {server}. Se ele não abrir, use este endereço:", "accent", "→")
    console.print(Text(f"  {page}", "dim2"), soft_wrap=True)
    try:
        subprocess.Popen(["xdg-open", page], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass
    activity.start("Esperando sua autorização")
    try:
        account = nextcloud.wait_login(server, endpoint, token)
    except KeyboardInterrupt:
        raise nextcloud.NextcloudError("Conexão cancelada.") from None
    finally:
        activity.stop()
    nextcloud.save_account(account)
    return account


def _gemini(arg: str) -> None:
    mode = {"on": "auto", "ligar": "auto", "desligar": "off", "ask": "perguntar"}.get(normalize_input(arg), normalize_input(arg))
    if mode in config.GEMINI_MODES:
        notice(config.set_gemini_mode(mode))
        from skills.gemini.skill import GeminiSkill

        if mode != "off" and not GeminiSkill().has_key():
            notice("Sem uma chave do Gemini, nada é encaminhado. Guarde uma com /chave gemini <chave>.", "warn", "·")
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
    if events.active():
        notice("Na janela, as cores são as do seu sistema. Os temas valem para o terminal.", "dim2", "·")
        return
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
    console.print()
    console.print(table)
    console.print(Text("  Na janela, a mesma versão fica em Configurações → Sobre o Kepler. O /status também a mostra.", "dim2"))


def _status(_: str) -> None:
    from core import cloud

    memory, disk = psutil.virtual_memory(), psutil.disk_usage("/")
    used = get_history_token_estimate()
    document = active_context.get_active_document()
    models = config.get_available_models()
    table = Table.grid(padding=(0, 2))
    table.add_column(style="dim2", justify="right")
    table.add_column()
    table.add_row("Versão", version.full())
    table.add_row("CPU", _meter(psutil.cpu_percent(interval=0.3)))
    table.add_row("RAM", _meter(memory.percent) + Text(f"  {memory.available / 1024**3:.1f} GB livres", "dim2"))
    table.add_row("Disco", _meter(disk.percent) + Text(f"  {disk.free / 1024**3:.0f} GB livres", "dim2"))
    table.add_row("Contexto", _meter(used * 100 / config.NUM_CTX) + Text(f"  ~{used} de {config.NUM_CTX} tokens", "dim2"))
    table.add_row("Ollama", Text(f"ativo, {len(models)} modelos", "ok") if models else Text("sem resposta", "error"))
    table.add_row("Modelo", config.model_label() if cloud.active() else f"{config.OLLAMA_MODEL} · {config.NUM_THREAD} núcleos")
    table.add_row("Modo", f"{render.mode_name()} · {'offline' if config.OFFLINE_MODE else 'online'}")
    table.add_row("Documento", document["name"] if document else Text("nenhum", "dim2"))
    console.print()
    console.print(table)


_LEVEL_WORDS = {
    "livre": policy.FREE, "ligar": policy.FREE, "on": policy.FREE, "permitir": policy.FREE,
    "perguntar": policy.ASK, "pergunte": policy.ASK,
    "desligada": policy.OFF, "desligar": policy.OFF, "off": policy.OFF, "bloquear": policy.OFF,
}


def _skills(arg: str) -> None:
    if arg:
        _skill_level(arg)
        return
    table = Table.grid(padding=(0, 2))
    table.add_column(style="accent")
    table.add_column(max_width=90)
    for skill in sorted(registry.all(), key=lambda s: s.name):
        text = Text(config.TOOL_BRIEFS.get(skill.name, skill.description))
        if skill.name in config.ONLINE_SKILLS:
            text.append("  (desativada: offline)" if config.OFFLINE_MODE else "  (usa internet)", "second")
        if policy.summary(skill.name) != policy.FREE:
            text.append(f"  ({policy.summary(skill.name)})", "warn")
        table.add_row(f"  {skill.name}", text)
    console.print()
    console.print(table)
    console.print(Text("\n  /skills <nome> mostra o que ela pode fazer; /skills <nome> [ação] livre|perguntar|desligada muda.", "dim2"))


def _skill_level(arg: str) -> None:
    """Mostra ou muda a permissão de uma habilidade ('docker perguntar') ou de uma ação ('terminal exec desligada')."""
    words = normalize_input(arg).split()
    skill = registry.get(words[0])
    level = _LEVEL_WORDS.get(words[-1]) if len(words) > 1 else None
    if not skill or len(words) > 3 or (len(words) > 1 and not level):
        names = ", ".join(sorted(s.name for s in registry.all()))
        notice(f"Use /skills <nome> [ação] livre, perguntar ou desligada. Nomes: {names}.", "warn", "·")
        return
    info = policy.info(skill.name)
    if level:
        action = words[1] if len(words) == 3 else ""
        try:
            policy.set_level(skill.name, action, level)
        except ValueError as exc:
            notice(str(exc), "error", "✗")
            return
        fast_cache.clear()
        label = next((text for names, text in info.actions if action in names.split()), "") if action else ""
        notice(f"{info.title}{f', {label.lower()}' if label else ''}: {level} ({policy.LEVELS[level]}).")
        return
    notice(f"{info.title}: {policy.own_level(skill.name)} ({policy.LEVELS[policy.own_level(skill.name)]}).", "accent", "·")
    width = max((len(text) for _, text in info.actions), default=0) + 2
    for names, text in info.actions:
        console.print(Text(f"  {names.split()[0]:<14}", "accent") + Text(f"{text:<{width}}") + Text(policy.own_level(skill.name, names.split()[0]), "dim2"))
    if info.asks:
        notice(f"Sempre pede autorização para: {info.asks[0].lower()}{info.asks[1:]}.", "dim2", "·")


def _skill_arguments() -> List[Tuple[str, str]]:
    options = []
    for skill in sorted(registry.all(), key=lambda s: s.name):
        options.append((f"{skill.name} ", policy.info(skill.name).title))
        options += [(f"{skill.name} {level}", text) for level, text in policy.LEVELS.items()]
    return options


def _transcription(arg: str) -> None:
    name = normalize_input(arg)
    if name in config.WHISPER_MODELS:
        notice(config.set_whisper_model(name))
        return
    for model, text in config.WHISPER_MODELS.items():
        active = model == config.WHISPER_MODEL_SIZE
        console.print(Text(f"  {'●' if active else '○'} {model:<8}", "accent" if active else "") + Text(text, "dim2"))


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
    result = str(registry.get("clipboard").execute(action="write", content=answer))
    if result.startswith("Erro"):
        notice(result, "error", "✗")
    else:
        notice("Última resposta copiada.")


def _redo(_: str) -> None:
    """Descarta a última resposta e faz a mesma pergunta de novo."""
    from actions.interaction import Interaction
    from ui.render import user_line

    starts = [i for i, message in enumerate(HISTORY) if message["role"] == "user"]
    if not starts:
        notice("Ainda não há pergunta para refazer.", "dim2", "·")
        return
    question = str(HISTORY[starts[-1]].get("content") or "")
    del HISTORY[starts[-1]:]
    fast_cache.forget(question)
    conversations.drop_last()
    user_line(question)
    Interaction.ask(question)


def _conversations(arg: str) -> None:
    """Lista, busca, abre e apaga as conversas guardadas; on e off ligam e desligam o histórico."""
    action, _, rest = arg.strip().partition(" ")
    action, rest = normalize_input(action), rest.strip()
    if action in ("on", "off"):
        conversations.set_enabled(action == "on")
        notice("As conversas serão guardadas." if action == "on" else "As conversas não serão mais guardadas. As que já estão continuam até você apagar.")
        return
    if action in ("abrir", "apagar"):
        found = _find_conversation(rest)
        if not found:
            notice(f"Não achei a conversa \"{rest}\". Use /conversas para ver a lista.", "warn", "·")
        elif action == "apagar":
            conversations.delete(found)
            notice("Conversa apagada.")
        else:
            _open_conversation(found)
        return
    query = rest if action == "buscar" else arg.strip()
    items = conversations.listing(query, limit=15)
    if not items:
        notice("Nenhuma conversa encontrada." if query else "Ainda não há conversas guardadas.", "dim2", "·")
        return
    table = Table(box=None, padding=(0, 2), show_header=False)
    for number, item in enumerate(items, 1):
        when = item["updated"].replace("T", " ")[:16]
        table.add_row(str(number), when, item["title"], ("1 pergunta" if item["questions"] == 1 else f"{item['questions']} perguntas") + (" · atual" if item["current"] else ""))
    console.print(table)
    console.print(Text("  /conversas abrir N continua uma delas; /conversas apagar N apaga.", "dim2"))


def _find_conversation(reference: str) -> Optional[str]:
    """Uma conversa pelo número na lista ou pelo identificador."""
    items = conversations.listing(limit=conversations.MAX_CONVERSATIONS)
    if reference.isdigit() and 1 <= int(reference) <= len(items):
        return items[int(reference) - 1]["id"]
    return next((item["id"] for item in items if item["id"] == reference), None)


def _open_conversation(conversation: str) -> None:
    """Põe a conversa no lugar da atual e mostra as perguntas e respostas dela."""
    try:
        data = conversations.open_conversation(conversation, HISTORY)
    except (OSError, ValueError) as exc:
        notice(str(exc), "error", "✗")
        return
    fast_cache.clear()
    events.emit("clear")
    turns = data.get("turns", [])
    # Conversas guardadas antes da hora de cada turno ficam com a data do começo
    started = data.get("started", "")
    for question, answer in zip(turns[::2], turns[1::2]):
        render.user_line(question["content"], question.get("at") or started)
        render.assistant_header("guardada", answer.get("at") or started)
        writer = render.StreamRenderer()
        writer.feed(answer["content"])
        writer.close()
        render.footer([])
    notice(f"Conversa de {data.get('started', '')[:10]} aberta. As próximas perguntas continuam nela.")


def _preferences(arg: str) -> None:
    """Lista, guarda e apaga as preferências que entram em todas as conversas."""
    action, _, rest = arg.strip().partition(" ")
    folded = normalize_input(action)
    if folded in ("apagar", "esquecer") and rest.strip().isdigit():
        removed = preferences.remove(int(rest))
        notice("Preferência apagada." if removed else "Não há preferência com esse número.", "ok" if removed else "warn", "✓" if removed else "·")
    elif folded in ("limpar", "esquecer") and not rest.strip():
        preferences.clear()
        notice("Esqueci todas as preferências.")
    elif arg.strip() and folded not in ("lista", "listar", "ver"):
        notice(preferences.add(rest if folded in ("adicionar", "guardar") else arg))
    else:
        items = preferences.load()
        if not items:
            notice("Nenhuma preferência guardada. Diga, por exemplo, \"lembre que eu prefiro respostas curtas\".", "dim2", "·")
            return
        for number, item in enumerate(items, 1):
            console.print(Text(f"  {number}  {item}"))
        console.print(Text("  /preferencias apagar N esquece uma; /preferencias limpar esquece todas.", "dim2"))
        return
    from memory.memory import refresh_system_prompt

    refresh_system_prompt()


def _me(arg: str) -> None:
    """Nome e e-mail do usuário: lidos do sistema, com a opção de escrever outros (memory/profile.py)."""
    from memory import profile

    action, _, rest = arg.strip().partition(" ")
    folded = normalize_input(action)
    if folded == "nome" and rest.strip():
        error = profile.save(name=rest)
    elif folded in ("email", "e-mail") and rest.strip():
        error = profile.save(email=rest)
    elif folded in ("sistema", "desktop", "padrao"):
        error = profile.save(name="", email="")
    elif arg.strip():
        notice("Use /eu nome <seu nome>, /eu email <seu e-mail> ou /eu sistema (volta ao das Configurações do Sistema).", "dim2", "·")
        return
    else:
        current = profile.load()
        table = Table.grid(padding=(0, 2))
        table.add_column(style="dim2", justify="right")
        table.add_column()
        table.add_row("Nome", (current.get("name") or "não sei") + ("  (escrito no Kepler)" if current.get("name_custom") else ""))
        table.add_row("E-mail", (current.get("email") or "não sei") + ("  (escrito no Kepler)" if current.get("email_custom") else ""))
        table.add_row("Vem de", current.get("source", ""))
        console.print()
        console.print(table)
        console.print(Text("  /eu nome <nome> ou /eu email <e-mail> escreve outro; /eu sistema volta ao do sistema. "
                           "O e-mail só vai para o modelo local, nunca para a nuvem.", "dim2"))
        return
    if error:
        notice(error, "error", "✗")
        return
    from memory.memory import refresh_system_prompt

    refresh_system_prompt()
    current = profile.load()
    notice(f"Agora sei: {current.get('name') or 'sem nome'}" + (f", {current['email']}" if current.get("email") else "") + ".")


def _examples(arg: str) -> None:
    """Tudo o que dá para pedir, por assunto (ui/examples.py)."""
    from ui.examples import EXAMPLES

    wanted = normalize_input(arg)
    groups: Dict[str, List[str]] = {}
    for example in EXAMPLES:
        if not wanted or wanted in normalize_input(example.group) or wanted in normalize_input(example.text):
            groups.setdefault(example.group, []).append(example.text.strip() + ("…" if not example.complete else ""))
    if not groups:
        notice("Nenhum exemplo com essa palavra. /exemplos sem nada mostra todos.", "dim2", "·")
        return
    for group, items in groups.items():
        console.print(Text(f"\n  {group}", "heading"))
        for item in items:
            console.print(Text(f"    • {item}"))
    console.print(Text("\n  Escreva do seu jeito: não precisa ser igual. /exemplos <assunto> filtra, como /exemplos lugares.", "dim2"))


def _memory(arg: str) -> None:
    """Mostra e apaga o que a memória pesquisável aprendeu (memory/recall.py)."""
    from memory.recall import DOC, FACT, STUDY, TURN, recall

    action, _, rest = arg.strip().partition(" ")
    folded = normalize_input(action)
    facts = recall.facts()
    if folded in ("apagar", "esquecer") and rest.strip().isdigit():
        number = int(rest)
        removed = 1 <= number <= len(facts) and recall.forget(facts[number - 1][0])
        notice("Esqueci essa." if removed else "Não há anotação com esse número.", "ok" if removed else "warn", "✓" if removed else "·")
    elif folded in ("isso", "ultima", "esquecer") and not rest.strip():
        if recall.forget_last():
            notice("Esqueci a última conversa e o que anotei dela.")
        else:
            notice("Não guardei nada da última resposta.", "dim2", "·")
    elif folded == "limpar" and not rest.strip():
        recall.clear((TURN, FACT, DOC))
        notice("Esqueci as conversas, as anotações e os documentos lidos. As pastas estudadas continuam (/memoria estudo limpar).")
    elif folded == "estudo" and normalize_input(rest) == "limpar":
        recall.clear((STUDY,))
        notice("Esqueci as pastas estudadas.")
    else:
        if not conversations.enabled():
            notice("O aprendizado está desligado junto com o guardar conversas (/conversas on liga).", "warn", "·")
        if facts:
            console.print(Text("  O que anotei sobre você:", "dim2"))
            for number, (_, text) in enumerate(facts, 1):
                console.print(Text(f"  {number}  {text}"))
        else:
            notice("Ainda não anotei nada sobre você. Conte, por exemplo, \"eu uso o Neovim\".", "dim2", "·")
        console.print(Text(
            f"  Também lembro de {recall.count(TURN)} perguntas, {recall.count(DOC)} trechos de documentos lidos "
            f"e {recall.count(STUDY)} de pastas estudadas.", "dim2"))
        folders = recall.studied()
        if folders:
            console.print(Text("  Pastas estudadas: " + ", ".join(folders) + " (/memoria estudo limpar esquece).", "dim2"))
        console.print(Text("  /memoria apagar N esquece uma anotação; /memoria isso, a última conversa; /memoria limpar, tudo.", "dim2"))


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
    _saved_copies.append(path)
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
    from ui import prompt

    reset_history()
    fast_cache.clear()
    conversations.new_conversation()
    _saved_copies.clear()
    prompt.new_conversation()
    events.emit("clear")
    notice("Conversa zerada.")


def _delete(arg: str) -> None:
    """Exclui a conversa. A janela já confirmou no próprio diálogo quando envia 'sim'."""
    from ui import prompt

    if normalize_input(arg) != "sim" and not guardrails.confirm_user_action(
        "Excluir a conversa", "As mensagens, o documento aberto e as perguntas no histórico serão apagados. Não dá para desfazer."
    ):
        notice("A conversa foi mantida.", "dim2", "·")
        return
    conversations.delete_current()
    reset_history()
    fast_cache.clear()
    active_context.clear()
    guardrails.forget_session()
    feedback.forget_session()
    registry.get("news").forget()
    copies = [str(path) for path in _saved_copies if path.exists()]
    _saved_copies.clear()
    screen.clear()
    try:
        prompt.new_conversation(forget=True)
    except OSError as exc:
        notice(f"A conversa foi excluída, mas não consegui limpar o histórico de digitação: {exc}", "error", "✗")
        return
    notice("Conversa excluída." + (f" A cópia que você salvou continua em {', '.join(copies)}" if copies else ""))


def _rate(arg: str) -> None:
    """Avalia a última resposta: /avaliar ruim [motivos] [o que deveria ter acontecido]."""
    word, _, comment = arg.strip().partition(" ")
    verdict = {"boa": feedback.GOOD, "bom": feedback.GOOD, "certo": feedback.GOOD, "ruim": feedback.BAD, "errado": feedback.BAD}.get(normalize_input(word))
    # Os motivos da janela (ouviu, demorou...) vêm no começo do comentário, separados por vírgula ou espaço
    reasons: List[str] = []
    words = comment.split()
    while words and all(normalize_input(part) in feedback.REASONS for part in words[0].split(",") if part):
        reasons += [normalize_input(part) for part in words.pop(0).split(",") if part]
    comment = " ".join(words)
    if not verdict:
        notice("Use /bom ou /ruim, seguido do motivo (" + ", ".join(feedback.REASONS) + ") e do que deveria ter acontecido.", "dim2", "·")
    elif not feedback.last_id():
        notice("Ainda não há resposta para avaliar nesta conversa.", "dim2", "·")
    elif feedback.rate(feedback.last_id(), verdict, reasons, comment):
        events.emit("rated", ref=feedback.last_id(), verdict=verdict)
        notice("Avaliação salva neste computador. Veja o resumo com /avaliacoes.")
    else:
        notice("Não consegui salvar a avaliação.", "error", "✗")


def _ratings(arg: str) -> None:
    """Resumo do funcionamento, relatório e controle do registro."""
    option, _, rest = arg.strip().partition(" ")
    option = normalize_input(option)
    if option in ("on", "off"):
        feedback.set_enabled(option == "on")
        notice("Registro automático ligado: anoto como cada pedido terminou, sem o texto." if option == "on" else "Registro automático desligado. Você ainda pode avaliar as respostas.")
        return
    if option == "apagar":
        if normalize_input(rest) != "sim" and not guardrails.confirm_user_action("Apagar o registro", "O registro de funcionamento e todas as avaliações serão apagados. Não dá para desfazer."):
            notice("O registro foi mantido.", "dim2", "·")
            return
        feedback.clear()
        notice("Registro e avaliações apagados.")
        return
    if option == "exportar":
        path = Path(rest.strip()).expanduser() if rest.strip() else feedback.FOLDER / f"relatorio-{datetime.now():%Y-%m-%d_%H%M%S}.md"
        if path.exists():
            notice(f"{path} já existe; escolha outro nome.", "error", "✗")
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(feedback.report(), encoding="utf-8")
            path.chmod(0o600)
        except OSError as exc:
            notice(f"Não foi possível salvar: {exc}", "error", "✗")
            return
        notice(f"Relatório salvo em {path}. Ele inclui os pedidos e as respostas que você avaliou como ruins.")
        return
    data = feedback.summary()
    notice(f"Últimos {data['days']} dias: {data['total']} pedidos, {data['flagged']} com sinal de problema. Avaliações: {data['good']} boas, {data['bad']} ruins.", "accent", "·")
    for signal in data["signals"]:
        console.print(Text(f"  {signal['count']:>4}  ", "accent") + Text(signal["text"]))
    for skill in [s for s in data["skills"] if s["failures"]]:
        console.print(Text(f"  {skill['name']:<14}", "accent") + Text(f"falhou {skill['failures']} de {skill['uses']} vezes"))
    for problem in data["problems"][:5]:
        console.print(Text("  ✗ ", "error") + Text(problem["question"][:80]) + Text("  " + (problem["comment"] or ", ".join(problem["reasons"]))[:80], "dim2"))
    if not data["enabled"]:
        notice("O registro automático está desligado. Para ligar: /avaliacoes on", "dim2", "·")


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
    console.print(table)
    console.print(Text("\n  Fale ou escreva naturalmente para o resto. /skills mostra o que sei fazer.", "dim2"))


COMMANDS: Tuple[Command, ...] = (
    Command(("/texto", "/text"), "digitar e ler, sem áudio", _set_mode("texto"), "Modo", phrases=("modo texto", "ativar modo texto")),
    Command(("/hibrido", "/híbrido", "/hybrid"), "digitar e ouvir a resposta", _set_mode("hibrido"), "Modo", phrases=("modo hibrido", "ativar modo hibrido")),
    Command(("/voz", "/voice"), "falar e ouvir", _set_mode("voz"), "Modo", phrases=("modo voz", "ativar modo voz")),
    Command(("/wake", "/wakeword"), "esperar a palavra de ativação antes de ouvir", _wake, "Modo", "on|off",
            lambda: (("on", "ativar"), ("off", "desativar"))),
    Command(("/offline",), "bloquear ferramentas que usam internet", _offline(True), "Modo", phrases=("modo offline", "ativar modo offline")),
    Command(("/online",), "liberar pesquisa, mapas, clima, Nextcloud e Gemini", _offline(False), "Modo", phrases=("modo online", "desativar modo offline")),
    Command(("/gemini",), "o que fazer quando eu não souber responder", _gemini, "Modo", "auto|perguntar|off",
            lambda: list(config.GEMINI_MODES.items())),
    Command(("/local",), "onde você está, para buscas por perto e rotas", _place, "Modo", "endereço|auto|apagar",
            lambda: (("auto", "detectar pelas redes Wi-Fi"), ("apagar", "esquecer o local e a permissão")),
            pattern=r"meu (?:endere[cç]o|local) (?:[eé]|agora [eé]) (.+)"),
    Command(("/nextcloud",), "conectar suas tarefas e sua agenda", _nextcloud, "Modo", "[endereço|tarefas|agenda|sair]",
            lambda: (("tarefas ", "escolher a lista das tarefas novas"), ("agenda ", "escolher o calendário dos eventos novos"), ("sair", "desconectar"))),
    Command(("/modelo", "/model"), "ver ou trocar o modelo de IA", _model, "Aparência e modelo", "[nome]",
            _model_names,
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar) (?:o |de )?modelo para (?:o )?(\S+)"),
    Command(("/cerebro",), "quem responde: o modelo local ou Gemini, Claude ou GPT com a sua chave", _brain, "Modo",
            "[local|gemini|claude|gpt] [modelo]",
            lambda: (("local", "modelo local, no computador"), ("gemini", "Google Gemini"), ("claude", "Anthropic Claude"), ("gpt", "OpenAI GPT"))),
    Command(("/chave",), "guarda no KWallet a chave de API do Gemini, do Claude ou do GPT", _key, "Modo", "<serviço> <chave>|sair"),
    Command(("/mcp",), "servidores MCP: ferramentas de outros programas como habilidades", _mcp, "Modo",
            "[recarregar|editar|segredo <nome> <valor>]",
            lambda: (("recarregar", "reconectar depois de editar"), ("editar", "abrir o mcp.json"), ("segredo", "guardar um token no KWallet"))),
    Command(("/imagens",), "por onde as imagens são geradas (Pollinations ou Cloudflare, de graça)", _images, "Modo",
            "[cloudflare <conta> <token>|sair]"),
    Command(("/eyes", "/olhos"), "Kepler Eyes: a câmera reconhece objetos ao vivo", _eyes, "Modo", "[on|off]",
            lambda: (("on", "ligar os olhos"), ("off", "desligar os olhos")),
            pattern=r"((?:lig|abr|ativ|deslig|fech|desativ)\w*) (?:os (?:seus |teus )?olhos|o kepler eyes|kepler eyes)"),
    Command(("/ktasks",), "integração com o KTasks: tarefas, rotina e agenda do dia", _ktasks, "Modo", "[on|off]",
            lambda: (("on", "ligar a integração"), ("off", "desligar a integração")),
            pattern=r"((?:ativ|lig|desativ|deslig)\w*) (?:a )?(?:integra[cç][aã]o (?:com |do )?(?:o )?)?k ?tasks"),
    Command(("/pensar", "/raciocinio", "/raciocínio", "/thinking"), "raciocinar antes de responder, nos modelos que têm esse modo",
            _thinking, "Aparência e modelo", "[on|off|mostrar|ocultar]",
            lambda: (("on", "pensar antes de responder"), ("off", "responder direto"), ("mostrar", "ver o raciocínio no terminal"),
                     ("ocultar", "esconder o raciocínio no terminal")),
            pattern=r"((?:ativ|lig|desativ|deslig)\w*) (?:o )?(?:modo de |modo )?(?:racioc[ií]nio|pensar|pensamento|thinking)"),
    Command(("/desempenho", "/cpu"), "quanto da CPU o modelo pode usar", _performance, "Aparência e modelo", "[perfil]",
            lambda: [(name, text) for name, (_, text) in config.CPU_PROFILES.items()]),
    Command(("/preview", "/previa", "/prévia"), "ver título e descrição do site ao passar o mouse sobre um link, na janela",
            _preview, "Aparência e modelo", "[on|off]",
            lambda: (("on", "mostrar o preview"), ("off", "não mostrar"))),
    Command(("/transcricao", "/transcrição"), "modelo que entende a sua fala", _transcription, "Aparência e modelo", "[base|small]",
            lambda: list(config.WHISPER_MODELS.items())),
    Command(("/tema", "/theme"), "ver ou trocar as cores", _theme, "Aparência e modelo", "[nome]",
            lambda: [(name, p.label) for name, p in theme.PALETTES.items()],
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar|que) (?:o )?tema para (?:o )?(.+)"),
    Command(("/nome", "/name"), "ver ou trocar o nome do assistente", _name, "Aparência e modelo", "[nome]",
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar|que) (?:o )?(?:seu nome|nome do assistente) para (.+)"),
    Command(("/copiar", "/copy"), "copiar a última resposta", _copy, "Conversa", phrases=("copie a resposta", "copia a resposta", "copiar a resposta")),
    Command(("/conversas", "/historico", "/histórico"), "abrir, buscar ou apagar conversas guardadas", _conversations, "Conversa",
            "[buscar termo|abrir N|apagar N|on|off]",
            lambda: (("buscar", "procurar nas conversas"), ("abrir", "continuar uma conversa"), ("apagar", "apagar uma conversa"),
                     ("on", "guardar as conversas"), ("off", "não guardar mais")), phrases=("minhas conversas", "historico de conversas")),
    Command(("/eu",), "seu nome e e-mail (lidos do sistema)", _me, "Conversa", "[nome <nome>|email <e-mail>|sistema]",
            lambda: (("nome ", "escrever outro nome"), ("email ", "escrever outro e-mail"), ("sistema", "usar o do sistema")),
            phrases=("qual e o meu nome", "quem sou eu", "meu nome e meu email")),
    Command(("/exemplos",), "o que você pode me pedir, por assunto", _examples, "Informações", "[assunto]",
            phrases=("o que voce pode fazer", "o que voce sabe fazer", "o que posso pedir", "me de exemplos", "quais sao suas habilidades")),
    Command(("/preferencias", "/preferências", "/lembrar"), "o que devo lembrar sobre você em todas as conversas", _preferences, "Conversa",
            "[texto|apagar N|limpar]",
            lambda: (("apagar ", "esquecer uma preferência"), ("limpar", "esquecer todas")),
            phrases=("minhas preferencias", "o que voce sabe sobre mim"),
            pattern=r"(?:lembr[ea](?:-se)?|guard[ea]|memoriz[ea]|saiba) (?:que |de que )((?:eu |meu |minha |meus |minhas ).{3,160})"),
    Command(("/memoria", "/memória"), "o que aprendi nas conversas e nos documentos lidos", _memory, "Conversa",
            "[apagar N|isso|limpar]",
            lambda: (("apagar ", "esquecer uma anotação"), ("isso", "esquecer a última conversa"), ("limpar", "esquecer tudo")),
            phrases=("o que voce lembra sobre mim", "o que voce lembra de mim", "o que voce aprendeu sobre mim", "sua memoria")),
    Command(("/esquecer",), "esquecer a última conversa", lambda _: _memory("isso"), "Conversa",
            phrases=("esquece isso", "esqueca isso", "esquece o que eu disse", "esqueca o que eu disse")),
    Command(("/refazer", "/redo"), "responder de novo a última pergunta", _redo, "Conversa",
            phrases=("refaca a resposta", "responda de novo", "refazer a resposta")),
    Command(("/salvar", "/export"), "salvar a conversa em Markdown", _export, "Conversa", "[arquivo]"),
    Command(("/doc", "/documento"), "ver ou fechar o documento ativo", _document, "Conversa", "[limpar]", lambda: (("limpar", "fechar documento"),)),
    Command(("/compact", "/compactar"), "resumir o que já foi conversado", _compact, "Conversa", phrases=("compactar contexto",)),
    Command(("/limpar", "/clear", "/reset"), "começar uma conversa nova", _reset, "Conversa", phrases=("limpar conversa", "nova conversa")),
    Command(("/excluir", "/apagar", "/delete"), "excluir a conversa e o que ela deixou no histórico", _delete, "Conversa",
            phrases=tuple(f"{verb} {what}" for verb in ("excluir", "exclua", "exclui", "apagar", "apague", "apaga", "deletar", "delete", "deleta")
                          for what in ("conversa", "a conversa", "esta conversa", "essa conversa"))),
    Command(("/status",), "computador, modelo, versão e uso do contexto", _status, "Informações"),
    Command(("/versao", "/versão", "/version", "/sobre"), "versão, commit e ambiente desta instalação", _about, "Informações",
            phrases=("qual e a sua versao", "qual a versao do kepler", "que versao e essa", "sobre o kepler")),
    Command(("/avaliar",), "dizer se a última resposta funcionou", _rate, "Informações", "boa|ruim [motivo] [o que você esperava]",
            lambda: (("boa", "funcionou"), ("ruim ", "algo deu errado"))),
    Command(("/bom", "/boa"), "a última resposta funcionou", lambda arg: _rate(f"boa {arg}"), "Informações", "[comentário]"),
    Command(("/ruim",), "a última resposta deu errado", lambda arg: _rate(f"ruim {arg}"), "Informações", "[motivo] [o que você esperava]",
            lambda: tuple(feedback.REASONS.items())),
    Command(("/avaliacoes", "/avaliações"), "como tenho funcionado e o que deu errado", _ratings, "Informações", "[exportar|apagar|on|off]",
            lambda: (("exportar", "salvar um relatório"), ("apagar", "apagar o registro e as avaliações"), ("on", "ligar o registro automático"), ("off", "desligar"))),
    Command(("/skills",), "ver o que o assistente sabe fazer e limitar cada habilidade", _skills, "Informações", "[nome] [permissão]", _skill_arguments,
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
    word = normalize_input(text).strip(" .!")
    if word == "fechar" and registry.get("application").last_opened:
        # Logo depois de abrir um programa, é ele que a pessoa quer fechar
        return False
    return word in EXIT_WORDS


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
