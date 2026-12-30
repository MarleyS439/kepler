"""
Motor do assistente para interfaces gráficas: troca mensagens em JSON, uma por linha, pela entrada e saída padrão.

A janela roda em outro processo. Assim ela nunca trava enquanto o modelo, a transcrição ou a voz ocupam este aqui,
e pode usar o Python e o Qt do sistema. Este módulo ocupa o lugar da barra de digitação do terminal (ui/prompt.py).

Recebe: message {text, quiet}, listen, skip, cancel, answer {id, allow}, complete {id, text, tab}, details, wake,
rate {ref, verdict, reasons, comment}.
Envia: state, details, busy {value}, user {text}, status {activity, label, levels}, reply {note}, text {delta},
footer {text, ref}, tool {name, detail, ok, seconds, error}, notice {text, style}, block {text}, ask {id, label, detail},
completions {id, items}, rated {ref, verdict}, clear, forget, exit.
"""

import hmac
import io
import json
import os
import queue
import secrets
import signal
import sys
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from config import config
from core import feedback, llm, settings, version, wallet
from memory import conversations, instructions, preferences
from memory.active_context import active_context
from memory.fast_cache import fast_cache
from memory.memory import get_history_token_estimate
from skills import policy
from skills.maps import location
from skills.ktasks import store as ktasks_store
from skills.nextcloud import client as nextcloud
from skills.registry import registry
from ui import events, prompt
from ui.commands import COMMANDS
from ui.completion import AssistantCompleter
from ui.theme import console

_MODES = ("texto", "voz", "hibrido")
_BLOCK_COLUMNS = 92
_MAX_COMPLETIONS = 40
# Prazo para encerrar depois que a janela fecha, mesmo que uma ferramenta esteja presa
_EXIT_SECONDS = 6


def current_mode() -> str:
    """Modalidade ativa, com o nome aceito por config.set_mode()."""
    if not config.SPEAK_ENABLED:
        return "texto"
    return "voz" if config.LISTEN_ENABLED else "hibrido"


class _Blocks(io.TextIOBase):
    """Recebe o que os comandos escrevem no console (tabelas e listas) e envia como texto de largura fixa."""

    def __init__(self) -> None:
        self._buffer = ""

    def writable(self) -> bool:
        return True

    def write(self, data: str) -> int:
        self._buffer += data
        return len(data)

    def flush(self) -> None:
        text, self._buffer = self._buffer, ""
        if text.strip():
            events.emit("block", text="\n".join(line.rstrip() for line in text.strip("\n").split("\n")))


class _KonstelaHost:
    """Ponte RPC entre a skill 'konstela' e o processo do navegador."""

    def __init__(self, bridge: "Bridge") -> None:
        self._bridge = bridge

    def send_action(self, action: str, **payload: Any) -> None:
        self._bridge.emit("browser_action", action=action, **payload)

    def request(self, kind: str, **payload: Any) -> Optional[Dict[str, Any]]:
        return self._bridge.request_browser(kind, **payload)


class Bridge:
    """Ligação com a janela."""

    def __init__(self, source: int, target: int, *, konstela: bool = False) -> None:
        """
        Args:
            source: Descritor de onde chegam as mensagens da janela.
            target: Descritor para onde vão os eventos.
            konstela: Ativa a ponte bidirecional para o painel lateral do Konstela.
        """
        self._in = os.fdopen(source, "r", encoding="utf-8", errors="replace")
        self._out = os.fdopen(target, "w", encoding="utf-8")
        self._write_lock = threading.Lock()
        self._messages: "queue.Queue[Tuple[str, bool, Any, bool]]" = queue.Queue()
        self._answers: "queue.Queue[Tuple[int, bool]]" = queue.Queue()
        self._queries: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._browser_lock = threading.Lock()
        self._browser_req_id = 0
        self._browser_waiters: Dict[int, Tuple[threading.Event, List[Optional[Dict[str, Any]]]]] = {}
        self._konstela = False
        self._skip = threading.Event()
        self._completer = AssistantCompleter(gui=True)
        self._ask_id = 0
        self._asks_lock = threading.Lock()
        self._pending_asks: Dict[int, Dict[str, Any]] = {}
        self._busy = False
        self._can_interrupt = False
        self._interrupted_this_turn = False
        self._interrupt_lock = threading.Lock()
        self._suppress_user_echo = False
        self._suppress_abort_notice = False
        self._drop_aborted_history = False
        self._cancel_listen = False
        self._last_user_query = ""
        self._last_user_page_context: Any = None
        self._pending_listen_page_context: Any = None
        self._remote_gw: Any = None
        self._closed = False
        # Serviços na nuvem cujos modelos estão sendo lidos em segundo plano
        self._loading_models: Set[str] = set()
        # Palavra de ativação ligada e a modalidade para a qual voltar quando ela for desligada
        saved = settings.load()
        self._mode = saved.get("desktop_mode") if saved.get("desktop_mode") in _MODES else "texto"
        self._wake = bool(saved.get("desktop_wake"))
        config.set_mode(self._mode)
        if self._wake and not konstela:
            config.set_wakeword(True)
        # O pedido atual veio de um botão das configurações: não entra na conversa
        self._quiet = False
        if konstela:
            self.enable_konstela()

    def enable_konstela(self) -> None:
        """Ativa o controle do navegador Konstela nesta sessão."""
        if self._konstela:
            return
        self._konstela = True
        from memory.memory import refresh_system_prompt
        from skills.konstela.skill import attach_host

        attach_host(_KonstelaHost(self))
        refresh_system_prompt()

    def request_browser(self, kind: str, timeout: float = 12.0, **payload: Any) -> Optional[Dict[str, Any]]:
        """Pede dados síncronos ao Konstela (texto da aba, captura de tela, abas abertas)."""
        if self._closed or not self._konstela:
            return None
        done = threading.Event()
        box: List[Optional[Dict[str, Any]]] = [None]
        with self._browser_lock:
            self._browser_req_id += 1
            req_id = self._browser_req_id
            self._browser_waiters[req_id] = (done, box)
        self.emit("browser_request", id=req_id, kind=kind, **payload)
        try:
            done.wait(timeout=timeout)
        finally:
            with self._browser_lock:
                self._browser_waiters.pop(req_id, None)
        return box[0]

    def start(self) -> None:
        """Passa a receber mensagens e envia o estado inicial."""
        events.attach(self.emit)
        # A janela mostra Markdown: o modelo passa a formatar as respostas
        config.RICH_REPLIES = True
        console.file = _Blocks()
        console.width = _BLOCK_COLUMNS
        self._attach_eyes()
        self.send_state()
        from ui.remote import remote_gateway

        remote_gateway.attach_bridge(self)
        if config.REMOTE_ENABLED:
            from ui.remote import resolve_remote_host

            remote_gateway.start(host=resolve_remote_host(config.REMOTE_USE_TAILSCALE))
        threading.Thread(target=self._read_loop, daemon=True, name="janela").start()
        threading.Thread(target=self._query_loop, daemon=True, name="consultas").start()

    def stop(self) -> None:
        """Avisa a janela de que o assistente encerrou."""
        self.emit("exit")

    # ---- envio

    @staticmethod
    def _image_account() -> str:
        """Final da conta da Cloudflare usada para gerar imagens; vazio quando é o Pollinations."""
        from skills.image import providers

        keys = providers.credentials()
        if not keys:
            return ""
        place = "lida das variáveis de ambiente" if os.getenv("CLOUDFLARE_API_TOKEN") else "token guardado no KWallet"
        return f"…{keys[0][-4:]} ({place})"

    def _save_brain_key(self, name: str, value: str) -> None:
        """Confere e guarda no KWallet a chave de um serviço na nuvem, vinda da tela de configurações."""
        from core import cloud
        from core.wallet import WalletError

        info = cloud.provider(name)
        if not info or not value.strip():
            self.emit("brain_key", provider=name, ok=False, text="Faltou a chave.")
            return
        try:
            chosen = cloud.connect(info.name, value.strip())
        except (cloud.CloudError, WalletError) as exc:
            text = f"Não salvei: {exc}."
            self.emit("brain_key", provider=info.name, ok=False, text=text[0].upper() + text[1:])
        else:
            self.emit("brain_key", provider=info.name, ok=True,
                      text=f"Chave conferida e guardada no KWallet ({cloud.key_hint(info.name)}). Modelo: {chosen}.")
        self._send_details()

    def _set_brain_model(self, name: str, chosen: str) -> None:
        """Modelo de um serviço na nuvem, escolhido na tela de configurações."""
        from core import cloud

        info = cloud.provider(name)
        if not info or not chosen.strip():
            return
        cloud.set_model(info.name, chosen.strip())
        self.emit("notice", text=f"{info.label}: respondendo com {chosen.strip()}.", style="ok", quiet=True)
        self.send_state()
        self._send_details()

    def _load_brain_models(self, names: List[str]) -> None:
        """Lê os modelos das contas em segundo plano e manda as configurações de novo."""
        from core import cloud

        try:
            for name in names:
                cloud.load_models(name)
        finally:
            self._loading_models.difference_update(names)
        self._send_details()

    def _describe_brains(self) -> List[Dict[str, Any]]:
        """Os serviços na nuvem para a tela de configurações: de onde vem a chave, qual modelo e quais há."""
        from core import cloud

        missing = [name for name in cloud.PROVIDERS
                   if cloud.key(name) and not cloud.models_loaded(name) and name not in self._loading_models]
        if missing:
            self._loading_models.update(missing)
            threading.Thread(target=self._load_brain_models, args=(missing,), daemon=True, name="cerebro-modelos").start()
        return [{"name": info.name, "label": info.label, "company": info.company, "free": info.free, "env": info.env,
                 "model": cloud.model(info.name), "configured": bool(cloud.key(info.name)),
                 "source": cloud.key_source(info.name), "hint": cloud.key_hint(info.name), "keys_url": info.keys_url,
                 "models": cloud.models(info.name), "models_loading": info.name in self._loading_models,
                 "paused": cloud.paused(info.name)}
                for info in cloud.PROVIDERS.values()]

    @staticmethod
    def _image_quota() -> str:
        from skills.image import providers

        quota = providers.quota()
        return providers.describe(quota) if quota else ""

    def _run_llamafile_action(self, action: str) -> None:
        from core import llamafile

        if action == "stop":
            llamafile.manager.stop()
            self.emit("notice", text="Servidor llamafile parado.", style="ok", quiet=True)
        elif action == "start":
            try:
                url = llamafile.manager.ensure_running()
                self.emit("notice", text=f"llamafile ativo em {url}.", style="ok", quiet=True)
            except llm.LLMError as exc:
                self.emit("notice", text=str(exc), style="error", quiet=True)
        self.send_state()
        self._send_details()

    def _save_image_account(self, account: str, token: str) -> None:
        """Confere e salva a conta da Cloudflare vinda da tela de configurações; o token nunca passa pela conversa."""
        from skills.image import providers

        problem = providers.verify(account.strip().lower(), token.strip())
        if problem:
            self.emit("notice", text=f"Não salvei: {problem}.", style="error")
        else:
            from core.wallet import WalletError

            try:
                providers.save_credentials(account.strip().lower(), token.strip())
                self.emit("notice", text="Cloudflare configurada no KWallet. As imagens passam a sair do FLUX.1.", style="ok")
            except WalletError as exc:
                self.emit("notice", text=f"Não salvei: {exc}.", style="error")
        self._send_details()

    def _attach_eyes(self) -> None:
        """Os olhos avisam a janela do que veem, de cada quadro da prévia e de quando desligam sozinhos."""
        from eyes.manager import eyes

        eyes.listener = lambda state: self.emit("eyes", **state)
        eyes.frame_listener = lambda frame: self.emit("eyes_frame", **{k: v for k, v in frame.items() if k != "type"})
        eyes.stopped_listener = lambda reason: self.emit("notice", text=reason, style="warn")

    def set_remote_gateway(self, gw: Any) -> None:
        self._remote_gw = gw

    def emit(self, kind: str, /, *, to_remote: bool = True, **data: Any) -> None:
        """Envia um evento, por qualquer thread. to_remote=False mantém o evento apenas no PC local."""
        if kind == "state_refresh":
            # Pedido interno de atualizar o estado da janela: envia imediatamente, sem passar para a janela
            self.send_state()
            return
        if kind == "user":
            text_u = str(data.get("text") or "").strip()
            if text_u and not text_u.startswith("/"):
                self._last_user_query = text_u
                if self._pending_listen_page_context is not None:
                    self._last_user_page_context = self._pending_listen_page_context
                    self._pending_listen_page_context = None
        if self._quiet:
            if kind == "user":
                return
            data["quiet"] = True
        payload = {"type": kind, **data}
        if to_remote:
            gw = self._remote_gw
            if gw is not None and gw.connected_count():
                gw.broadcast(payload)
            else:
                from ui.remote import remote_gateway

                if remote_gateway.connected_count():
                    remote_gateway.broadcast(payload)
        line = json.dumps(payload, ensure_ascii=False)
        with self._write_lock:
            try:
                self._out.write(line + "\n")
                self._out.flush()
            except (OSError, ValueError):
                # A janela fechou; a leitura também percebe e encerra
                pass

    def send_state(self) -> None:
        """Envia o que a janela mostra o tempo todo."""
        from core import cloud

        document = active_context.get_active_document()
        self.emit(
            "state",
            name=config.ASSISTANT_NAME,
            model=config.OLLAMA_MODEL,
            local_backend=config.LOCAL_BACKEND,
            local_model=config.local_model_label(),
            brain=config.model_label(),
            mode=current_mode(),
            offline=config.OFFLINE_MODE,
            wake=config.WAKEWORD_ENABLED and config.LISTEN_ENABLED,
            wake_word=config.wake_word()[0],
            context=round(get_history_token_estimate() * 100 / config.NUM_CTX),
            context_stats=self._context_stats(),
            brain_name=cloud.active() or "local",
            voice=config.VOICE_NAME,
            voice_speed=config.VOICE_SPEED,
            document=document["name"] if document else "",
            version=version.short(),
        )

    @staticmethod
    def _context_stats() -> Dict[str, Any]:
        """De onde vêm os tokens do contexto, para o anel da barra de digitação."""
        from memory.memory import HISTORY, estimate_tokens

        system = estimate_tokens(HISTORY[0].get("content") or "") if HISTORY else 0
        turns = [m for m in HISTORY[1:] if m.get("role") in ("user", "assistant")]
        return {
            "limit": config.NUM_CTX,
            # A conversa é resumida quando passa desta parte do contexto (ver memory.HISTORY_BUDGET)
            "budget": int(config.NUM_CTX * 0.6),
            "system": system,
            "conversation": sum(estimate_tokens(m.get("content") or "") for m in HISTORY[1:]),
            "questions": sum(1 for m in turns if m["role"] == "user"),
            "answers": sum(1 for m in turns if m["role"] == "assistant"),
        }

    def _send_details(self) -> None:
        """Envia o que só aparece nas telas de configuração e de habilidades."""
        from core import antigravity_engine, cloud, llamafile
        from skills.mcp import skill as mcp

        from ui.remote import pairing_uri, remote_gateway, render_qr_png, resolve_remote_host, tailscale_ip

        active_host = remote_gateway.host if remote_gateway._thread and remote_gateway._thread.is_alive() else resolve_remote_host(config.REMOTE_USE_TAILSCALE)
        qr_path = ""
        qr_pin = ""
        qr_url = ""
        qr_stamp = 0
        if config.REMOTE_ENABLED:
            scheme = "wss" if remote_gateway.tls_enabled else "ws"
            qr_url = f"{scheme}://{active_host}:{remote_gateway.port}/ws"
            session = remote_gateway.current_pairing_session()
            qr_pin = session.pin_formatted
            qr_stamp = int(session.expires_at * 1000)
            qr_path = render_qr_png(pairing_uri(active_host, remote_gateway.port, session, tls=remote_gateway.tls_enabled))
        place, account = location.saved_place(), nextcloud.load_account()
        self.emit(
            "details",
            models=[{"name": name, "size": f"{size:.1f} GB".replace(".", ",")} for name, size in config.get_model_sizes().items()],
            local_backend=config.LOCAL_BACKEND,
            llamafile_path=config.LLAMAFILE_PATH,
            llamafile_url=config.LLAMAFILE_URL,
            llamafile_files=llamafile.discover_files(config.LLAMAFILE_PATH),
            llamafile_status=llamafile.manager.status(),
            cpu=config.CPU_PROFILE,
            thinking=config.THINKING,
            ktasks=config.KTASKS,
            ktasks_found=ktasks_store.installed(),
            remote=config.REMOTE_ENABLED,
            remote_connected=remote_gateway.connected_count(),
            remote_devices=len(remote_gateway.list_devices()),
            remote_use_tailscale=config.REMOTE_USE_TAILSCALE,
            remote_tailscale_ip=tailscale_ip(),
            remote_host=active_host,
            remote_port=remote_gateway.port,
            remote_qr_path=qr_path,
            remote_qr_pin=qr_pin,
            remote_qr_url=qr_url,
            remote_qr_stamp=qr_stamp,
            images=self._image_account(),
            mcp=[{"name": server.label, "ok": server.connection is not None, "tools": len(server.tools), "error": server.error}
                 for server in mcp.servers()],
            mcp_error=mcp.config_error,
            brain=cloud.active() or "local",
            engine=config.ENGINE,
            active_engine=config.active_engine(),
            antigravity_available=antigravity_engine.is_available(),
            brains=self._describe_brains(),
            wallet=wallet.available(),
            images_quota=self._image_quota(),
            thinking_supported=llm.supports_thinking(),
            link_preview=config.LINK_PREVIEW,
            cpu_profiles=[{"name": name, "text": f"{cores} núcleos, {text}"} for name, (cores, text) in config.CPU_PROFILES.items()],
            place=place.name if place else "",
            nextcloud=account.server if account else "",
            nextcloud_hint="" if account else nextcloud.desktop_server(),
            skills=[
                self._describe_skill(skill.name) for skill in sorted(registry.all(), key=lambda s: self._skill_order(s.name))
            ],
            levels=[{"name": name, "text": text} for name, text in policy.LEVELS.items()],
            whisper=config.WHISPER_MODEL_SIZE,
            whisper_models=[{"name": name, "text": text} for name, text in config.WHISPER_MODELS.items()],
            voice=config.VOICE_NAME,
            voices=config.available_piper_voices(),
            voice_speed=config.VOICE_SPEED,
            commands=[{"name": c.names[0], "usage": c.usage, "text": c.help, "group": c.group} for c in COMMANDS if c.gui],
            feedback=self._feedback(),
            reasons=[{"name": name, "text": text} for name, text in feedback.REASONS.items()],
            examples=self._home()["examples"],
            profile=self._profile(),
            conversations=conversations.listing(),
            conversations_enabled=conversations.enabled(),
            memory=self._memory(),
            preferences=preferences.load(),
            instructions=instructions.load(),
            instructions_max=instructions.MAX_CHARS,
            version=version.info(),
        )

    @staticmethod
    def _profile() -> Dict[str, Any]:
        from memory import profile

        return profile.load()

    @staticmethod
    def _home() -> Dict[str, Any]:
        """Tela inicial: o primeiro nome do usuário e os exemplos que funcionam agora."""
        from memory import profile
        from skills.ktasks.skill import enabled as ktasks_enabled
        from skills.registry import registry
        from ui import examples

        eyes = registry.get("eyes")
        ready = {
            examples.ONLINE: not config.OFFLINE_MODE,
            examples.KTASKS: ktasks_enabled(),
            examples.NEXTCLOUD: nextcloud.load_account() is not None,
            examples.CAMERA: bool(eyes and eyes.available()),
        }
        me = profile.load()
        return {"user": me.get("first_name", ""), "examples": examples.as_list(ready)}

    @staticmethod
    def _memory() -> Dict[str, Any]:
        """O que a memória pesquisável aprendeu, para a página de configurações."""
        from memory.recall import DOC, STUDY, TURN, recall

        try:
            return {"facts": [text for _, text in recall.facts()], "turns": recall.count(TURN), "documents": recall.count(DOC),
                    "study": recall.count(STUDY), "folders": recall.studied()}
        except Exception:
            return {"facts": [], "turns": 0, "documents": 0, "study": 0, "folders": []}

    @staticmethod
    def _feedback() -> Dict[str, Any]:
        data = feedback.summary()
        for skill in data["skills"]:
            info = policy.info(skill["name"])
            skill.update(title=info.title, icon=info.icon)
        # A lista serve para conferir; o relatório exportado tem tudo
        data["problems"] = data["problems"][:30]
        return data

    @staticmethod
    def _skill_order(name: str) -> int:
        return list(policy.CATALOG).index(name) if name in policy.CATALOG else len(policy.CATALOG)

    @staticmethod
    def _describe_skill(name: str) -> Dict[str, Any]:
        info = policy.info(name)
        return {
            "name": name, "title": info.title, "icon": info.icon, "group": info.group, "asks": info.asks,
            "online": name in config.ONLINE_SKILLS, "level": policy.own_level(name), "summary": policy.summary(name),
            "actions": [
                {"name": names.split()[0], "text": text, "level": policy.own_level(name, names.split()[0])} for names, text in info.actions
            ],
        }

    # ---- recebimento

    def dispatch_remote(self, message: Dict[str, Any]) -> None:
        """Recebe mensagens vindas do aplicativo Android pareado via WebSocket."""
        if not isinstance(message, dict) or not message.get("type"):
            return
        self._handle_incoming(message, from_remote=True)

    def _handle_incoming(self, message: Dict[str, Any], *, from_remote: bool = False) -> None:
        kind = message["type"]
        if kind == "message":
            quiet = bool(message.get("quiet"))
            raw_text = str(message.get("text") or "")
            page_ctx = message.get("page_context")
            if not quiet and raw_text.strip() and not raw_text.strip().startswith("/"):
                self._last_user_query = raw_text.strip()
                self._last_user_page_context = page_ctx
            self._messages.put((raw_text, quiet, page_ctx, True))
            if not quiet:
                self._skip.set()
        elif kind == "listen":
            if self._busy:
                self._skip.set()
            self._pending_listen_page_context = message.get("page_context")
            self._messages.put((prompt.LISTEN, False, message.get("page_context"), True))
        elif kind == "fallback_switch":
            self._handle_fallback_switch(message)
        elif kind == "voice_settings":
            if message.get("voice"):
                config.set_piper_voice(str(message["voice"]))
            if message.get("speed") is not None:
                config.set_voice_speed(float(message["speed"]))
            if message.get("whisper") in config.WHISPER_MODELS:
                config.set_whisper_model(str(message["whisper"]))
            self.send_state()
            self._send_details()
        elif kind == "skip":
            self._skip.set()
            if not self._busy:
                self._messages.put(("", False, None, True))
                self.emit("status", activity="", label="", levels=[], speaking=False)
        elif kind == "cancel":
            from core.agent import agent
            from skills.konstela.live import live_browser

            live_browser.cancel()
            agent.cancel()
            self._interrupt()
        elif kind == "browser_pause":
            from skills.konstela.live import live_browser

            live_browser.pause(str(message.get("reason") or "paused"))
        elif kind == "browser_resume":
            from skills.konstela.live import live_browser

            live_browser.resume()
        elif kind == "browser_takeover":
            from skills.konstela.live import live_browser

            live_browser.takeover()
        elif kind == "answer":
            try:
                answer_id = int(message.get("id") or 0)
            except (ValueError, TypeError):
                answer_id = 0
            if from_remote:
                from skills.guardrails import LEVEL_REMOTE_APPROVABLE, audit_log

                with self._asks_lock:
                    pending = self._pending_asks.get(answer_id)
                nonce = str(message.get("nonce") or "")
                valid_remote = (
                    pending is not None
                    and pending.get("level") == LEVEL_REMOTE_APPROVABLE
                    and time.time() <= float(pending.get("expires_at") or 0.0)
                    and bool(pending.get("nonce"))
                    and hmac.compare_digest(nonce, str(pending["nonce"]))
                )
                if not valid_remote:
                    audit_log("remote", "answer", f"ask_id={answer_id}", "BLOCKED: level2_or_invalid_nonce")
                    return
            self._answers.put((answer_id, message.get("allow") is True))
        elif kind == "browser_response":
            try:
                req_id = int(message.get("id") or 0)
            except (ValueError, TypeError):
                req_id = 0
            with self._browser_lock:
                waiter = self._browser_waiters.get(req_id)
            if waiter is not None:
                done, box = waiter
                data = message.get("data")
                box[0] = data if isinstance(data, dict) else {}
                done.set()
        elif kind == "konstela_hello":
            self.enable_konstela()
            if "engines" in message or "default_engine" in message:
                from skills.konstela.skill import set_konstela_engines

                set_konstela_engines(message.get("engines"), str(message.get("default_engine") or ""))
            self.send_state()
        elif kind == "unload":
            if not self._busy:
                threading.Thread(target=llm.unload, daemon=True, name="unload-modelo").start()
        elif kind == "eyes_preview":
            from eyes.manager import eyes

            eyes.set_preview(message.get("on") is True)
        elif kind == "brain_key":
            threading.Thread(target=self._save_brain_key, args=(str(message.get("provider") or ""), str(message.get("key") or "")),
                             daemon=True, name="cerebro-chave").start()
        elif kind == "brain_model":
            threading.Thread(target=self._set_brain_model, args=(str(message.get("provider") or ""), str(message.get("model") or "")),
                             daemon=True, name="cerebro-modelo").start()
        elif kind == "set_engine":
            chosen = str(message.get("engine") or "kepler").strip().lower()
            config.set_engine(chosen)
            self.emit("notice", text=f"Motor do assistente: {'Antigravity' if config.ENGINE == 'antigravity' else 'Kepler padrão'}.", style="ok", quiet=True)
            self.send_state()
            self._send_details()
        elif kind == "set_local_backend":
            chosen = str(message.get("backend") or "ollama").strip().lower()
            try:
                msg = config.set_local_backend(chosen)
                fast_cache.clear()
                llm.warmup_async()
                self.emit("notice", text=msg, style="ok", quiet=True)
            except ValueError as exc:
                self.emit("notice", text=str(exc), style="error", quiet=True)
            self.send_state()
            self._send_details()
        elif kind == "set_llamafile_path":
            raw_path = str(message.get("path") or "").strip()
            try:
                msg = config.set_llamafile_path(raw_path)
                if raw_path:
                    config.set_local_backend("llamafile")
                fast_cache.clear()
                llm.warmup_async()
                self.emit("notice", text=msg, style="ok", quiet=True)
            except FileNotFoundError as exc:
                self.emit("notice", text=str(exc), style="error", quiet=True)
            self.send_state()
            self._send_details()
        elif kind == "set_llamafile_url":
            raw_url = str(message.get("url") or "").strip()
            msg = config.set_llamafile_url(raw_url)
            fast_cache.clear()
            self.emit("notice", text=msg, style="ok", quiet=True)
            self.send_state()
            self._send_details()
        elif kind == "llamafile_action":
            act = str(message.get("action") or "").strip().lower()
            threading.Thread(target=self._run_llamafile_action, args=(act,), daemon=True, name="llamafile-ctl").start()
        elif kind == "set_link_preview":
            config.set_link_preview(message.get("enabled") is True)
            self.emit(
                "notice",
                text="Prévia de sites ligada." if config.LINK_PREVIEW else "Prévia de sites desligada.",
                style="ok",
                quiet=True,
            )
            self._send_details()
        elif kind == "set_assistant_name":
            new_name = str(message.get("name") or "").strip()
            try:
                msg = config.set_assistant_name(new_name)
                self.emit("notice", text=msg, style="ok", quiet=True)
            except ValueError as exc:
                self.emit("notice", text=str(exc), style="error", quiet=True)
            self.send_state()
            self._send_details()
        elif kind == "delete_all_data":
            from core.agent import agent
            from memory.cleanup import delete_all_user_data
            from skills.konstela.live import live_browser

            live_browser.cancel()
            agent.cancel()
            delete_all_user_data()
            self.emit("clear")
            self.emit("forgotten")
            self.emit("conversations_list", items=[])
            self.emit(
                "notice",
                text="Todos os dados foram apagados. Os modelos baixados foram mantidos.",
                style="ok",
                quiet=True,
            )
            self.send_state()
            self._send_details()
            self.send_remote_details()
        elif kind == "image_account":
            threading.Thread(target=self._save_image_account, args=(str(message.get("account") or ""), str(message.get("token") or "")),
                             daemon=True, name="imagens-conta").start()
        elif kind == "eyes_ping":
            from eyes.manager import eyes

            eyes.touch()
        elif kind == "wake":
            llm.wake()
        elif kind in ("complete", "details", "rate", "today", "preview"):
            self._queries.put(message)
        elif kind == "get_details":
            threading.Thread(target=self.send_remote_details, daemon=True, name="remote-details").start()
        elif kind == "switch_brain":
            prov = str(message.get("provider") or "local").strip().lower()
            chosen = str(message.get("model") or "").strip()
            label = self._apply_fallback_selection(prov, chosen)
            self.send_state()
            self._queries.put({"type": "details"})
            self.send_remote_details()
            self.emit("notice", text=f"Cérebro ativo: {label}.", style="ok", quiet=True)
        elif kind == "list_conversations":
            q = str(message.get("query") or "")
            self.emit("conversations_list", items=conversations.listing(q, limit=50))
        elif kind == "open_conversation":
            from core.agent import agent
            from skills.konstela.live import live_browser

            conv_id = str(message.get("id") or "").strip()
            if conv_id:
                live_browser.cancel()
                agent.cancel()
                self._remote_open_conversation(conv_id)
        elif kind == "new_conversation":
            from core.agent import agent
            from memory.memory import reset_history
            from skills.konstela.live import live_browser

            live_browser.cancel()
            agent.cancel()
            conversations.new_conversation()
            reset_history()
            self.emit("clear")
            self.send_state()
            self.send_remote_details()
        elif kind == "clear_conversation":
            from core.agent import agent
            from memory.memory import reset_history
            from skills.konstela.live import live_browser

            live_browser.cancel()
            agent.cancel()
            conversations.delete_current()
            reset_history()
            self.emit("clear")
            self.send_state()
            self.send_remote_details()
        elif kind == "delete_conversation":
            from core.agent import agent
            from memory.memory import reset_history
            from skills.konstela.live import live_browser

            conv_id = str(message.get("id") or "").strip()
            if conv_id:
                was_current = conv_id == conversations.current()
                if was_current:
                    live_browser.cancel()
                    agent.cancel()
                conversations.delete(conv_id)
                if was_current:
                    reset_history()
                    self.emit("clear")
                self.emit("conversations_list", items=conversations.listing(limit=50))
                self.send_state()
                self.send_remote_details()

    def _read_loop(self) -> None:
        for line in self._in:
            try:
                message = json.loads(line)
                if not isinstance(message, dict) or "type" not in message:
                    continue
            except (ValueError, TypeError):
                continue
            self._handle_incoming(message)
        self._close()

    def _close(self) -> None:
        """A janela fechou: nega o que estiver pendente, cancela o pedido atual e encerra."""
        self._closed = True
        from core import antigravity_engine, llamafile
        from ui.remote import remote_gateway

        llamafile.manager.stop()
        antigravity_engine.shutdown()
        remote_gateway.stop()
        if self._konstela:
            from skills.konstela.skill import attach_host

            attach_host(None)
        with self._browser_lock:
            for done, _box in self._browser_waiters.values():
                done.set()
            self._browser_waiters.clear()
        self._messages.put((prompt.EXIT, False, None, True))
        self._answers.put((0, False))
        self._interrupt()
        timer = threading.Timer(_EXIT_SECONDS, os._exit, (0,))
        timer.daemon = True
        timer.start()

    def _apply_fallback_selection(self, prov: str, chosen: str) -> str:
        """Troca imediatamente o modelo ativo (Ollama local ou nuvem) e limpa pausas/cache."""
        from core import cloud

        if prov in ("local", "ollama"):
            config.set_brain("local")
            if chosen and chosen != config.OLLAMA_MODEL:
                config.set_model(chosen)
                settings.save(brain="local", model=config.OLLAMA_MODEL)
            fast_cache.clear()
            llm.warmup_async()
            return f"Ollama local ({config.OLLAMA_MODEL})"
        info = cloud.provider(prov)
        if not info:
            return config.model_label()
        if chosen:
            cloud.set_model(info.name, chosen)
        config.set_brain(info.name, chosen)
        cloud.resume(info.name)
        fast_cache.clear()
        return f"{info.label} ({cloud.model(info.name)})"

    def _handle_fallback_switch(self, message: Dict[str, Any]) -> None:
        """Troca para o modelo clicado no card de fallback, interrompe o turno atual e reinicia a consulta."""
        prov = str(message.get("provider") or "").strip().lower()
        chosen = str(message.get("model") or "").strip()
        if not prov:
            return
        retry = message.get("retry", True) is not False
        target_label = self._apply_fallback_selection(prov, chosen)
        self.send_state()
        self._queries.put({"type": "details"})

        retry_query = str(message.get("text") or self._last_user_query or "").strip()
        page_ctx = message.get("page_context") if "page_context" in message else self._last_user_page_context
        if not (retry and retry_query):
            self.emit("notice", text=f"Modelo alterado para {target_label}.", style="ok")
            return

        # Barge-in na voz e interrupção limpa do processamento em andamento antes de reprocessar no novo modelo
        self._skip.set()
        interrupted = False
        with self._interrupt_lock:
            self._messages.put((retry_query, False, page_ctx, False))
            if self._busy and self._can_interrupt and not self._interrupted_this_turn:
                self._interrupted_this_turn = True
                self._suppress_abort_notice = True
                self._drop_aborted_history = True
                interrupted = True
        msg_txt = (
            f"Trocado para {target_label}. Interrompendo processamento anterior e reiniciando…"
            if interrupted
            else f"Trocado para {target_label}. Reiniciando processamento…"
        )
        self.emit("notice", text=msg_txt, style="ok")
        if interrupted:
            signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)

    def _interrupt(self) -> None:
        with self._interrupt_lock:
            if not (self._busy and self._can_interrupt and not self._interrupted_this_turn):
                # Fora de um turno ocupado, pode estar ouvindo o microfone em Interaction.read() -> listen()
                if not self._busy:
                    self._cancel_listen = True
                    # No modo de voz contínua, clicar em parar/cancelar encerra a escuta contínua até o usuário religar
                    if config.LISTEN_ENABLED:
                        config.set_mode("hibrido" if config.SPEAK_ENABLED else "texto")
                        self._keep_mode()
                        self.send_state()
                    self._skip.set()
                    self._messages.put(("", False, None, True))
                    self.emit("status", activity="", label="", levels=[], speaking=False)
                return
            self._interrupted_this_turn = True
        if config.LISTEN_ENABLED:
            config.set_mode("hibrido" if config.SPEAK_ENABLED else "texto")
            self._keep_mode()
            self.send_state()
        # Só um sinal na própria thread principal interrompe uma leitura de rede em andamento
        signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)

    def _query_loop(self) -> None:
        """Consultas que podem demorar, como a lista de modelos, sem atrasar o botão de cancelar."""
        while True:
            message = self._queries.get()
            try:
                if message["type"] == "details":
                    self._send_details()
                elif message["type"] == "preview":
                    self._send_preview(str(message.get("url") or ""))
                elif message["type"] == "rate":
                    self._rate(message)
                elif message["type"] == "today":
                    from skills.ktasks.skill import glance

                    self.emit("today", **glance(), **self._home())
                elif self._queries.empty():
                    self.emit("completions", id=message.get("id"), items=self._complete(str(message.get("text") or ""), bool(message.get("tab"))))
            except Exception as exc:
                print(f"Consulta da janela: {exc}", file=sys.stderr)

    def _rate(self, message: Dict[str, Any]) -> None:
        """Salva uma avaliação mesmo com um pedido em andamento."""
        ref, verdict = str(message.get("ref") or ""), str(message.get("verdict") or "")
        saved = feedback.rate(ref, verdict, map(str, message.get("reasons") or ()), str(message.get("comment") or ""))
        self.emit("rated", ref=ref, verdict=verdict, saved=saved)
        if saved:
            self._send_details()

    def _send_preview(self, url: str) -> None:
        """Preview de um link da conversa: busca quando ligado (ou no painel do Konstela); o fetch confere o destino."""
        if (not config.LINK_PREVIEW and not self._konstela) or not url:
            return
        from skills.browser.preview import fetch_preview

        data = fetch_preview(url)
        if data:
            self.emit("preview", **data)

    def _complete(self, text: str, requested: bool) -> List[Dict[str, str]]:
        items = []
        for option in self._completer.get_completions(Document(text), CompleteEvent(completion_requested=requested)):
            cut = len(text) + option.start_position
            items.append({"text": text[:cut] + option.text, "label": option.display_text.strip(), "detail": option.display_meta_text})
            if len(items) == _MAX_COMPLETIONS:
                break
        return items

    # ---- no lugar da barra de digitação, pela thread principal

    @staticmethod
    def _apply_page_context(page_ctx: Any) -> None:
        """Anexa (ou registra passivamente) o contexto da aba aberta do Konstela."""
        if not isinstance(page_ctx, dict) or page_ctx.get("clear"):
            active_context.attached = False
            doc = active_context.get_active_document()
            if doc and doc.get("type") in ("web", "text"):
                active_context.clear()
            return
        url = str(page_ctx.get("url") or "").strip()
        title = str(page_ctx.get("title") or "").strip()
        selection = str(page_ctx.get("selection") or "").strip()
        text = str(page_ctx.get("text") or "").strip()
        if not text and not selection:
            active_context.attached = False
            return
        body = (f"[Trecho selecionado]\n{selection}\n\n{text}" if selection else text)[:16_000]
        label = title or url or "página aberta"
        if url:
            body = f"URL: {url}\nTítulo: {label}\n\n{body}"
        if page_ctx.get("attach") is True:
            active_context.attach(label, body)
        else:
            active_context.attached = False
            active_context.set_active_document(label, url, "web", body)

    def consume_suppress_user_echo(self) -> bool:
        val, self._suppress_user_echo = self._suppress_user_echo, False
        return val

    def consume_suppress_abort_notice(self) -> bool:
        val, self._suppress_abort_notice = self._suppress_abort_notice, False
        return val

    def consume_drop_aborted_history(self) -> bool:
        val, self._drop_aborted_history = self._drop_aborted_history, False
        return val

    def consume_cancel_listen(self) -> bool:
        val, self._cancel_listen = self._cancel_listen, False
        return val

    def get(self, timeout: Optional[float]) -> Optional[str]:
        """Próxima mensagem (vazia se só pediram para concluir a fala), ou None se o prazo acabar."""
        if self._closed:
            return prompt.EXIT
        try:
            text, self._quiet, page_ctx, echo_user = (
                self._messages.get(timeout=timeout) if timeout != 0 else self._messages.get_nowait()
            )
        except queue.Empty:
            return None
        self._suppress_user_echo = not echo_user
        if self._konstela and text not in (prompt.EXIT, ""):
            self._apply_page_context(page_ctx)
        if text == prompt.LISTEN and config.LISTEN_ENABLED:
            # O microfone já está em uso: o botão equivale a Enter
            return ""
        return text

    @contextmanager
    def working(self) -> Iterator[None]:
        """Marca o período em que o assistente está ocupado com um pedido."""
        self._skip.clear()
        self._cancel_listen = False
        with self._interrupt_lock:
            self._busy = True
            self._can_interrupt = True
            self._interrupted_this_turn = False
            self._suppress_abort_notice = False
            self._drop_aborted_history = False
        self.emit("busy", value=True)
        try:
            yield
        finally:
            if self._konstela and active_context.attached:
                active_context.attached = False
            with self._interrupt_lock:
                self._can_interrupt = False
                self._interrupted_this_turn = False
                self._suppress_abort_notice = False
                self._drop_aborted_history = False
                self._busy = False
            self._keep_mode()
            self.emit("busy", value=False)
            self.send_state()
            if self._quiet:
                self._queries.put({"type": "details"})
            self._quiet = False

    def _keep_mode(self) -> None:
        """Salva a modalidade, se mudou, e evita que desligar a palavra de ativação deixe o microfone sempre aberto."""
        wake = config.WAKEWORD_ENABLED and config.LISTEN_ENABLED
        if self._wake and not wake and current_mode() == "voz":
            config.set_mode(self._mode)
        elif not wake:
            self._mode = current_mode()
        if (wake, self._mode) != (self._wake, settings.load().get("desktop_mode")):
            settings.save(desktop_mode=self._mode, desktop_wake=wake)
        self._wake = wake

    def skip_requested(self) -> bool:
        """Indica se a pessoa quer interromper a fala."""
        if self._skip.is_set():
            self._skip.clear()
            return True
        return False

    def new_conversation(self, forget: bool) -> None:
        """Na janela, as mensagens das setas ficam só na memória dela."""
        if forget:
            self.emit("forget")

    def confirm_remote_pair(self, device_name: str, pin: str) -> bool:
        """Pede confirmação no computador (estilo KDE Connect) para parear um aparelho Android."""
        formatted = f"{pin[:3]}-{pin[3:]}" if len(pin) == 6 else pin
        return self.confirm(
            f"Parear celular '{device_name}'?",
            f"PIN de verificação: {formatted}\nAutorize apenas se o mesmo código aparecer no celular.",
        )

    def notify_remote_paired(self, device_name: str, via: str = "QR Code") -> None:
        """Avisa na janela que um aparelho Android foi pareado e atualiza detalhes."""
        self.emit("notice", text=f"Celular '{device_name}' pareado via {via}.", style="ok")
        self._send_details()

    def send_remote_details(self) -> None:
        """Envia modelos, cérebros e conversas para o app Android conectado."""
        from core import cloud

        self.emit(
            "remote_details",
            brain=cloud.active() or "local",
            local_model=config.OLLAMA_MODEL,
            local_models=list(config.get_model_sizes().keys()),
            brains=[
                {
                    "name": info.name,
                    "label": info.label,
                    "company": info.company,
                    "model": cloud.model(info.name),
                    "models": cloud.models(info.name),
                    "configured": bool(cloud.key(info.name)),
                    "paused": cloud.paused(info.name),
                }
                for info in cloud.PROVIDERS.values()
            ],
            conversations=conversations.listing(limit=40),
        )

    def _remote_open_conversation(self, conv_id: str) -> None:
        from memory.memory import HISTORY

        try:
            data = conversations.open_conversation(conv_id, HISTORY)
        except (OSError, ValueError) as exc:
            self.emit("notice", text=str(exc), style="error")
            return
        self.emit("clear")
        for turn in data.get("turns", []):
            role = turn.get("role")
            content = str(turn.get("content") or "")
            if not content:
                continue
            if role == "user":
                self.emit("user", text=content)
            elif role == "assistant":
                self.emit("reply", note="")
                self.emit("text", delta=content)
        self.send_state()
        self.send_remote_details()

    def confirm(self, label: str, detail: str, *, level: Optional[int] = None, diff_preview: str = "") -> bool:
        """
        Pergunta se uma ação está autorizada.
        Nível 2 (somente PC local) nunca é enviado ao Android; Nível 1 inclui nonce único e TTL de 60 s.
        """
        from skills.guardrails import LEVEL_REMOTE_APPROVABLE, classify_permission_level

        effective_level = classify_permission_level(label, detail) if level is None else level
        nonce = secrets.token_urlsafe(12)
        expires_at = time.time() + 60.0
        with self._asks_lock:
            self._ask_id += 1
            ask_id = self._ask_id
            self._pending_asks[ask_id] = {
                "level": effective_level,
                "nonce": nonce,
                "expires_at": expires_at,
                "label": label,
            }
        allow_remote = effective_level == LEVEL_REMOTE_APPROVABLE
        extra: Dict[str, Any] = {"level": effective_level}
        if allow_remote:
            extra.update(nonce=nonce, ttl=60, diff_preview=diff_preview)
        self.emit("ask", to_remote=allow_remote, id=ask_id, label=label, detail=detail, **extra)
        allowed = False
        try:
            while not self._closed:
                answered, allowed = self._answers.get()
                if answered == ask_id:
                    break
                allowed = False
        finally:
            with self._asks_lock:
                self._pending_asks.pop(ask_id, None)
            self.emit("ask_end", to_remote=allow_remote, id=ask_id)
        self.emit("notice", text=f"{label}: {'autorizado' if allowed else 'negado'}", style="ok" if allowed else "dim2")
        return allowed


def start(*, konstela: bool = False) -> Bridge:
    """Reserva a entrada e a saída padrão para a conversa com a janela e começa a atendê-la."""
    source, target = os.dup(0), os.dup(1)
    # Bibliotecas e programas chamados daqui não podem ler as mensagens nem escrever no meio delas
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    bridge = Bridge(source, target, konstela=konstela)
    bridge.start()
    prompt.use(bridge)
    return bridge
