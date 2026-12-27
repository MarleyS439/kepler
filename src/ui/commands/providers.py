"""Integrações externas: nuvem, chaves, MCP, imagens, olhos, KTasks e Nextcloud."""

import subprocess

from rich.text import Text

from actions.intent_router import normalize_input
from memory.fast_cache import fast_cache
from skills.nextcloud import client as nextcloud
from skills.nextcloud.skill import choose as choose_list
from ui.render import activity

from . import _runtime as rt


def _brain(arg: str) -> None:
    """Escolhe quem responde: o modelo local ou um serviço na nuvem com a sua chave."""
    from core import cloud

    words = arg.split()
    if not words:
        for name in ("local", *cloud.PROVIDERS):
            info = cloud.PROVIDERS.get(name)
            active = name == (cloud.active() or "local")
            title = f"Local ({rt.config.OLLAMA_MODEL})" if name == "local" else f"{info.label} ({cloud.model(name)})"
            source = {"env": f"chave em {info.env}", "wallet": "chave no KWallet"}.get(cloud.key_source(name), "") if info else ""
            detail = ("no computador, de graça e privado" if name == "local" else
                      ("sem chave: /key " + name + " <chave>") if not cloud.key(name) else
                      f"{source} ({cloud.key_hint(name)}), " + ("cota gratuita do Google" if info.free else "pago, na sua conta da " + info.company))
            if info and cloud.paused(name):
                detail += f" · falhou há pouco: {cloud.paused(name)}"
            rt.console.print(Text(f"  {'●' if active else '○'} {title:<34}", "accent" if active else "") + Text(detail, "dim2"))
        return
    if normalize_input(words[0]) in ("local", "ollama"):
        rt.config.set_brain("local")
        rt.llm.warmup_async()
        rt.notice(f"Respondendo com o modelo local ({rt.config.OLLAMA_MODEL}).")
        return
    info = cloud.provider(words[0])
    if not info:
        rt.notice("Use /brain local, gemini, claude ou gpt (e, se quiser, o modelo).", "warn", "·")
        return
    if not cloud.key(info.name):
        rt.notice(f"Falta a chave do {info.label}: /key {info.name} <chave>, ou em Configurações → Quem responde. Crie em {info.keys_url}.", "warn", "·")
        return
    rt.config.set_brain(info.name, words[1] if len(words) > 1 else "")
    # Escolher de novo é pedir para tentar já, sem esperar a pausa depois de uma falha
    cloud.resume(info.name)
    rt.llm.warmup_async()
    cost = "dentro da cota gratuita do Google" if info.free else f"cada mensagem é cobrada na sua conta da {info.company}"
    rt.notice(f"Respondendo com {cloud.label(info.name)} ({cost}). O modelo local fica de reserva. "
           f"{'' if not rt.config.OFFLINE_MODE else 'Com o modo offline ligado, continua o local. '}"
           "As conversas passam a ir para o serviço; para voltar: /brain local.")


def _key(arg: str) -> None:
    """Guarda (no KWallet) ou apaga a chave de API de um serviço na nuvem."""
    from core import cloud
    from core.wallet import WalletError
    from ui import prompt

    words = arg.split()
    info = cloud.provider(words[0]) if words else None
    if not info or len(words) != 2:
        rt.notice("Use /key gemini|claude|gpt <chave>, ou /key <serviço> exit.", "warn", "·")
        return
    if normalize_input(words[1]) in ("sair", "apagar", "remover", "off", "exit", "delete", "remove", "forget"):
        rt.notice(f"Apaguei a chave do {info.label} do KWallet." if cloud.disconnect(info.name) else f"Não havia chave do {info.label} no KWallet.")
        return
    # A chave não fica no histórico das setas nem no arquivo dele
    prompt.forget_secret(words[1])
    try:
        chosen = cloud.connect(info.name, words[1])
    except (cloud.CloudError, WalletError) as exc:
        rt.notice(f"Não salvei: {exc}.", "error", "✗")
        return
    rt.notice(f"Chave do {info.label} conferida e guardada no KWallet ({cloud.key_hint(info.name)}). Modelo: {chosen}. "
           f"Para usar: /brain {info.name}.")


def _mcp(arg: str) -> None:
    """Servidores MCP: estado, recarregar, editar o mcp.json e guardar segredos no KWallet."""
    from core.wallet import WalletError, write as wallet_write
    from skills.mcp import client, skill as mcp
    from ui import prompt

    words = arg.split()
    first = normalize_input(words[0]) if words else ""
    if first in ("segredo", "secret"):
        if len(words) != 3:
            rt.notice("Use /mcp secret <nome> <valor>; no mcp.json, escreva \"kwallet:<nome>\" no lugar do valor.", "warn", "·")
            return
        prompt.forget_secret(words[2])
        try:
            wallet_write(client.secret_entry(words[1]), words[2])
        except WalletError as exc:
            rt.notice(f"Não salvei: {exc}.", "error", "✗")
            return
        rt.notice(f"Segredo '{words[1]}' guardado no KWallet. Use \"kwallet:{words[1]}\" no mcp.json e depois /mcp reload.")
        return
    if first in ("editar", "edit"):
        path = client.ensure_config()
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        rt.notice(f"Abri {path}. Depois de salvar, use /mcp reload.")
        return
    if first in ("recarregar", "reload", "reiniciar", "reconnect", "reconectar"):
        activity.start("Conectando aos servidores MCP")
        try:
            mcp.reload()
        finally:
            activity.stop()
    elif first:
        rt.notice("Use /mcp, /mcp reload, /mcp edit ou /mcp secret <nome> <valor>.", "warn", "·")
        return
    if mcp.config_error:
        rt.notice(f"Não li os servidores: {mcp.config_error}.", "error", "✗")
    servers = mcp.servers()
    if not servers:
        rt.notice(f"Nenhum servidor MCP configurado. Use /mcp edit para abrir {client.CONFIG_FILE} (mesmo formato do Claude Desktop).", "warn", "·")
        return
    for server in servers:
        if server.connection:
            tools = ", ".join(tool["name"] for tool in server.tools[:8]) + ("…" if len(server.tools) > 8 else "")
            rt.console.print(Text(f"  ● {server.label:<20}", "accent") + Text(f"{len(server.tools)} ferramentas: {tools}", "dim2"))
        else:
            rt.console.print(Text(f"  ○ {server.label:<20}", "warn") + Text(server.error or "conectando…", "dim2"))


def _images(arg: str) -> None:
    """Mostra por onde as imagens são geradas, configura a Cloudflare ou volta ao Pollinations."""
    from skills.image import providers

    words = arg.split()
    if words and normalize_input(words[0]) == "cloudflare":
        if len(words) != 3:
            rt.notice("Use /images cloudflare <ID da conta> <token>. O passo a passo está no README, em Gerar imagens.", "warn", "·")
            return
        account, token = words[1].lower(), words[2]
        from ui import prompt

        # O token não fica no histórico das setas nem no arquivo dele
        prompt.forget_secret(token)
        problem = providers.verify(account, token)
        if problem:
            rt.notice(f"Não salvei: {problem}.", "error", "✗")
            return
        from core.wallet import WalletError

        try:
            providers.save_credentials(account, token)
        except WalletError as exc:
            rt.notice(f"Não salvei: {exc}. Sem o KWallet, use as variáveis CLOUDFLARE_ACCOUNT_ID e CLOUDFLARE_API_TOKEN.", "error", "✗")
            return
        rt.notice("Cloudflare configurada no KWallet. As imagens passam a sair do FLUX.1, de graça até a cota do dia.")
    elif words and normalize_input(words[0]) in ("sair", "off", "remover", "apagar", "exit", "delete", "remove", "forget"):
        rt.notice("Apaguei a conta da Cloudflare. As imagens voltam a sair do Pollinations." if providers.forget_credentials()
               else "Não havia conta da Cloudflare configurada.")
    elif not words:
        keys = providers.credentials()
        if keys:
            quota = providers.quota()
            rt.notice(f"Gerando pela Cloudflare (FLUX.1, conta …{keys[0][-4:]}); o Pollinations fica de reserva. Para remover: /images exit.")
            if quota:
                rt.notice(providers.describe(quota), "warn" if quota.percent >= 80 else "ok", "·")
        else:
            rt.notice("Gerando pelo Pollinations, sem conta (uma imagem a cada 45 s, até 768×768, com a marca dele). Para mais qualidade, de graça: "
                   "/images cloudflare <ID da conta> <token>.", "warn", "·")
    else:
        rt.notice("Use /images, /images cloudflare <ID da conta> <token> ou /images exit.", "warn", "·")


def _eyes(arg: str) -> None:
    """Liga, desliga ou mostra os olhos (webcam)."""
    from eyes.manager import EyesError, eyes
    from skills.eyes import skill as eyes_skill

    word = normalize_input(arg)
    if eyes.stopped_listener is None:
        eyes.stopped_listener = lambda reason: rt.notice(reason, "warn", "·")
    try:
        if word.startswith(("desativ", "deslig", "fech", "disab")) or word in ("off", "nao", "0", "no", "false"):
            rt.notice(eyes_skill.stop())
        elif word.startswith(("ativ", "lig", "abr", "enab")) or word in ("on", "sim", "1", "yes", "true", "show"):
            activity.start("Abrindo os olhos")
            try:
                answer = eyes_skill.start()
            finally:
                activity.stop()
            rt.notice(answer)
        elif not word or word == "status":
            state = eyes.summary()
            if not state["on"]:
                rt.notice(state.get("error") or "Olhos desligados. Ligue com /eyes on.", "warn" if state.get("error") else "ok", "·")
            else:
                stats = state.get("stats") or {}
                usage = f" Usando {stats['cpu_percent']:g}% de um núcleo e {stats['memory_mb']} MB." if stats else ""
                rt.notice(f"Olhos ligados. {eyes_skill.look()}{usage}")
        else:
            rt.notice("Use /eyes on, /eyes off ou /eyes.", "warn", "·")
    except EyesError as exc:
        rt.notice(str(exc), "error", "✗")


def _ktasks(arg: str) -> None:
    """Liga ou desliga a integração com o KTasks; sem argumento, diz como está."""
    from skills.ktasks import store

    word = normalize_input(arg)
    if word.startswith(("desativ", "deslig", "disab")) or word in ("off", "nao", "0", "no", "false"):
        rt.config.set_ktasks(False)
        fast_cache.clear()
        rt.notice("Integração com o KTasks desligada. Tarefas voltam a ir para o Nextcloud, se conectado, ou para as notas.")
        return
    if word.startswith(("ativ", "lig", "enab")) or word in ("on", "sim", "1", "yes", "true", "enable", "enabled"):
        if not store.installed():
            rt.notice(f"Não achei os dados do KTasks em {store.database_path()}. Abra o KTasks uma vez e tente de novo.", "warn", "·")
            return
        rt.config.set_ktasks(True)
        fast_cache.clear()
    elif word:
        rt.notice("Use /ktasks on ou /ktasks off.", "warn", "·")
        return
    if not rt.config.KTASKS:
        found = "" if store.installed() else " (e o KTasks não foi encontrado neste computador)"
        rt.notice(f"Integração com o KTasks desligada{found}. Ligue com /ktasks on.")
        return
    rt.notice("Integração com o KTasks ligada: pergunte \"como está meu dia?\", \"minha rotina de hoje\", \"minhas tarefas\" "
           "ou peça \"crie a tarefa pagar boleto amanhã às 9h\". O diário fica de fora.")


def _nextcloud(arg: str) -> None:
    account = nextcloud.load_account()
    word, _, value = arg.partition(" ")
    choice = normalize_input(word)
    if choice in ("sair", "desconectar", "apagar", "exit", "disconnect", "remove", "delete", "forget"):
        if not account:
            rt.notice("Nenhum Nextcloud conectado.", "dim2", "·")
        elif nextcloud.disconnect(account):
            rt.notice("Nextcloud desconectado, e a senha do assistente foi revogada.")
        else:
            rt.notice("Apaguei a conta daqui, mas não consegui revogar a senha. Revogue em Configurações → Segurança, no Nextcloud.", "warn", "·")
        return
    if rt.config.OFFLINE_MODE:
        rt.notice("Preciso da internet para isso. Use /online.", "warn", "·")
        return
    try:
        if not account or (arg and choice not in ("tarefas", "tasks", "agenda", "calendar")):
            account = _connect_nextcloud(arg)
        activity.start("Consultando o Nextcloud")
        collections = nextcloud.Client(account).collections()
        if choice in ("tarefas", "tasks", "agenda", "calendar") and value.strip():
            field = "tasks" if choice in ("tarefas", "tasks") else "agenda"
            chosen = choose_list(collections, field == "tasks", value.strip(), "")
            setattr(account, field, chosen.path)
            nextcloud.save_account(account)
    except nextcloud.NextcloudError as exc:
        activity.stop()
        rt.notice(str(exc), "error", "✗")
        return
    finally:
        activity.stop()
    rt.notice(f"Conectado a {account.server}")
    for tasks, title, default in ((True, "Tarefas", account.tasks), (False, "Agenda", account.agenda)):
        usable = [c for c in collections if (c.tasks if tasks else c.events) and c.writable]
        active = choose_list(collections, tasks, "", default) if usable else None
        for index, item in enumerate(usable):
            rt.console.print(Text(f"  {title if not index else '':<9}", "dim2") + Text(f"{'●' if item is active else '○'} {item.name}", "accent" if item is active else ""))
    rt.console.print(Text("  Troque com /nextcloud tasks <lista> ou /nextcloud calendar <calendário>.", "dim2"))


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
    rt.notice(f"Autorize o acesso no navegador, em {server}. Se ele não abrir, use este endereço:", "accent", "→")
    rt.console.print(Text(f"  {page}", "dim2"), soft_wrap=True)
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


def _remote(arg: str) -> None:
    """Liga, desliga, alterna Tailscale/local, lista dispositivos ou exibe PIN e QR Code para o app Android."""
    from ui import events
    from ui.remote import pairing_uri, remote_gateway, render_qr_ascii, render_qr_png, resolve_remote_host, tailscale_ip

    parts = arg.strip().split(maxsplit=1)
    word = normalize_input(parts[0]) if parts else ""
    rest = normalize_input(parts[1].strip()) if len(parts) > 1 else ""
    raw_rest = parts[1].strip() if len(parts) > 1 else ""
    if word in ("off", "desligar", "parar", "stop", "0", "nao"):
        rt.config.set_remote(False)
        remote_gateway.stop()
        rt.notice("Acesso remoto Android desligado.")
        return
    if word in ("tailscale", "ts"):
        if rest in ("off", "0", "nao", "desligar", "local"):
            rt.config.set_remote_use_tailscale(False)
            host = resolve_remote_host(False)
            if rt.config.REMOTE_ENABLED:
                remote_gateway.restart(host=host)
            rt.notice(f"Tailscale desativado: modo apenas local ({host}:{remote_gateway.port}).")
            return
        if rest in ("on", "1", "sim", "ligar"):
            rt.config.set_remote_use_tailscale(True)
            host = resolve_remote_host(True)
            if rt.config.REMOTE_ENABLED:
                remote_gateway.restart(host=host)
            ts = tailscale_ip()
            if ts:
                rt.notice(f"Tailscale ativado: usando {host}:{remote_gateway.port}.")
            else:
                rt.notice(f"Tailscale não detectado; usando rede local ({host}:{remote_gateway.port}).", "warn", "·")
            return
        rt.notice("Use /remote tailscale on ou /remote tailscale off.", "warn", "·")
        return
    if word == "local":
        rt.config.set_remote_use_tailscale(False)
        host = resolve_remote_host(False)
        if rt.config.REMOTE_ENABLED:
            remote_gateway.restart(host=host)
        rt.notice(f"Modo apenas local ativo ({host}:{remote_gateway.port}).")
        return
    if word in ("devices", "dispositivos", "lista"):
        devs = remote_gateway.list_devices()
        if not devs:
            rt.notice("Nenhum aparelho Android pareado ainda.", "dim2", "·")
            return
        for d in devs:
            rt.console.print(Text(f"  • {d['name']} ({d['id']}) · pareado em {d['paired_at'][:16].replace('T', ' ')}", "dim2"))
        return
    if word in ("unpair", "desparear", "remover") and raw_rest:
        if remote_gateway.unpair_device(raw_rest):
            rt.notice(f"Dispositivo '{raw_rest}' removido.")
        else:
            rt.notice(f"Não encontrei dispositivo '{raw_rest}'.", "warn", "·")
        return
    target_host = resolve_remote_host(rt.config.REMOTE_USE_TAILSCALE)
    if word in ("rotate", "novo", "trocar", "renovar", "token"):
        remote_gateway.rotate_token()
        rt.config.set_remote(True)
        port = remote_gateway.restart(host=target_host)
        rt.notice(f"Novo token e sessão de pareamento gerados. Gateway ativo em {target_host}:{port}:")
    elif word in ("on", "ligar", "iniciar", "start", "pair", "parear", "1", "sim") or not word:
        if word or not rt.config.REMOTE_ENABLED:
            rt.config.set_remote(True)
        port = remote_gateway.restart(host=target_host)
        mode_lbl = "Tailscale" if (rt.config.REMOTE_USE_TAILSCALE and tailscale_ip()) else "apenas local"
        rt.notice(f"Gateway Android ativo ({mode_lbl} · {target_host}:{port} · conectados: {remote_gateway.connected_count()}).")
    else:
        rt.notice("Use /remote [on|off|pair|local|tailscale on|off|rotate|devices|unpair <nome>].", "warn", "·")
        return
    # Gera sessão e QR Code únicos a cada pareamento (estilo KDE Connect)
    session = remote_gateway.new_pairing_session()
    scheme = "wss" if remote_gateway.tls_enabled else "ws"
    rt.console.print(Text(f"  {scheme}://{target_host}:{port}/ws", "accent"))
    rt.console.print(Text(f"  PIN de pareamento (3 min): {session.pin_formatted}", "accent"))
    uri = pairing_uri(target_host, port, session, tls=remote_gateway.tls_enabled)
    if events.active():
        import time as _time

        qr_png = render_qr_png(uri)
        if qr_png:
            ws_url = f"{scheme}://{target_host}:{port}/ws"
            events.emit(
                "remote_qr",
                path=qr_png,
                pin=session.pin_formatted,
                url=ws_url,
                stamp=int(_time.time() * 1000),
            )
            events.emit(
                "tool",
                name="android",
                title=f"QR Code de pareamento Android · PIN {session.pin_formatted}",
                detail=f"{ws_url} · PIN {session.pin_formatted}",
                ok=True,
                seconds=0.0,
                image=qr_png,
            )
            return
    qr = render_qr_ascii(uri)
    if qr:
        rt.console.print(Text("\n  Escaneie no app Android (Parear → Ler QR Code):", "dim2"))
        for line in qr.splitlines():
            rt.console.print(Text(f"  {line}"), no_wrap=True, overflow="ignore")
