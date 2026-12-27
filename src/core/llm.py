"""
Cliente único do Ollama.

Toda chamada ao modelo de conversa passa por aqui para garantir que os parâmetros de
carregamento (num_ctx e num_thread) sejam SEMPRE idênticos. O Ollama recarrega o modelo
inteiro do disco quando qualquer um deles muda entre requisições, o que custa dezenas de
segundos em máquinas sem GPU.
"""

import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Iterator, List, Tuple

import requests

from config import config
from config.paths import BASE_DIR

PERF_LOG_FILE = BASE_DIR / "perf.log"

# Tempo parado até o modelo (cerca de 2 GB) sair da RAM. Ele volta quando o usuário começa a digitar ou falar.
KEEP_ALIVE = int(os.getenv("KEPLER_KEEP_ALIVE", "600"))
# Leitura generosa: a primeira chamada inclui carregar o modelo do disco.
TIMEOUT = (4, 300)
# O raciocínio sai do mesmo limite de tokens da resposta: sem esta folga, o modelo pensa e não chega a responder
THINKING_TOKENS = int(os.getenv("KEPLER_THINKING_TOKENS", "2048"))

_session = requests.Session()
_last_used = 0.0
# Até quando o modelo está na RAM com certeza, e com qual configuração foi carregado
_ready_until = 0.0
_ready_setup: Tuple[Any, ...] = ()
# O que cada modelo sabe fazer, segundo o Ollama ("tools", "thinking", "vision"...)
_capabilities: Dict[str, FrozenSet[str]] = {}


class LLMError(RuntimeError):
    """Falha de comunicação com o Ollama, com mensagem pronta para o usuário."""


@dataclass
class Chunk:
    """Fragmento de uma resposta em streaming."""

    text: str = ""
    # Trecho do raciocínio, quando ele está ligado; não faz parte da resposta
    thinking: str = ""
    done: bool = False
    truncated: bool = False
    tokens: int = 0
    tokens_per_second: float = 0.0
    cached_tokens: int = 0


def options(num_predict: int = 700, temperature: float = 0.25) -> Dict[str, Any]:
    """Monta as opções de inferência com os parâmetros de carregamento fixos."""
    return {
        "num_ctx": config.NUM_CTX,
        "num_thread": config.NUM_THREAD,
        "temperature": temperature,
        "top_p": 0.9,
        "repeat_penalty": 1.15,
        "num_predict": num_predict,
    }


def _setup() -> Tuple[Any, ...]:
    """O que faz o Ollama recarregar o modelo quando muda."""
    return config.OLLAMA_MODEL, config.NUM_CTX, config.NUM_THREAD


def _mark_ready(setup: Tuple[Any, ...]) -> None:
    global _ready_until, _ready_setup
    _ready_until, _ready_setup = time.monotonic() + KEEP_ALIVE, setup


def _cloud() -> str:
    """O serviço na nuvem que responde agora; vazio quando é o modelo local (ou turno com dados sensíveis)."""
    from core import cloud
    from core.privacy import is_sensitive_turn

    if is_sensitive_turn():
        return ""
    return cloud.answering()


def is_loading() -> bool:
    """Indica se uma resposta agora ainda depende de carregar o modelo do disco."""
    if _cloud():
        return False
    return time.monotonic() > _ready_until or _ready_setup != _setup()


def capabilities(model: str = "") -> FrozenSet[str]:
    """O que o modelo sabe fazer, segundo o Ollama. Vazio se o servidor não responder; a resposta fica guardada."""
    model = model or config.OLLAMA_MODEL
    if model not in _capabilities:
        try:
            response = _session.post(f"{config.OLLAMA_BASE}/api/show", json={"model": model}, timeout=5)
            found = response.json().get("capabilities") if response.ok else None
        except (requests.exceptions.RequestException, ValueError):
            return frozenset()
        _capabilities[model] = frozenset(found or ())
    return _capabilities[model]


def supports_thinking(model: str = "") -> bool:
    if not model and _cloud():
        return False
    return "thinking" in capabilities(model)


def thinking_active() -> bool:
    """O raciocínio está ligado e o modelo atual tem esse modo. Pedir a um modelo sem ele dá erro no Ollama."""
    return config.THINKING and supports_thinking()


def _payload(messages: List[Dict[str, Any]], stream: bool, think: Any = None, **opts: Any) -> Dict[str, Any]:
    global _last_used
    _last_used = time.monotonic()
    think = thinking_active() if think is None else think
    if think and "num_predict" in opts:
        opts["num_predict"] += THINKING_TOKENS
    return {
        "model": config.OLLAMA_MODEL,
        "messages": messages,
        "stream": stream,
        "think": think,
        "keep_alive": KEEP_ALIVE,
        "options": options(**opts),
    }


def _friendly_error(exc: Exception) -> LLMError:
    if isinstance(exc, requests.exceptions.ConnectionError):
        return LLMError("O Ollama não está respondendo. Inicie com: sudo systemctl start ollama")
    if isinstance(exc, requests.exceptions.Timeout):
        return LLMError("O modelo demorou demais para responder. Tente um modelo menor com /model.")
    response = getattr(exc, "response", None)
    if response is not None:
        if response.status_code == 404:
            return LLMError(
                f"O modelo '{config.OLLAMA_MODEL}' não está instalado. "
                f"Baixe com: ollama pull {config.OLLAMA_MODEL}"
            )
        try:
            return LLMError(f"O Ollama recusou o pedido: {response.json().get('error')}")
        except ValueError:
            pass
    return LLMError(f"Falha ao falar com o Ollama: {exc}")


def _log_perf(provider_used: str, model: str, *, cached_tokens: int = 0, tokens: int = 0, load_ms: float = 0.0) -> None:
    """Registra telemetria leve de inferência (sem prompts completos nem segredos)."""
    try:
        BASE_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        line = (
            f"{ts} | provider={provider_used} | model={model} "
            f"| cached={cached_tokens} | out={tokens} | load_ms={load_ms:.1f}\n"
        )
        fd = os.open(PERF_LOG_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def stream_chat(messages: List[Dict[str, Any]], num_predict: int = 700) -> Iterator[Chunk]:
    """
    Conversa com o modelo em streaming: o serviço na nuvem escolhido ou o Ollama.

    Se o serviço falhar antes de mandar texto, o modelo local responde no lugar, e o serviço fica de lado por alguns
    minutos. Fechar o gerador antes do fim encerra a conexão, e o modelo interrompe a geração.

    Raises:
        LLMError: Servidor indisponível, modelo ausente ou erro durante a geração.
    """
    problem = ""
    name = _cloud()
    if name == "groq":
        from memory.memory import PROVIDER_INPUT_BUDGETS, estimate_tokens

        est_in = sum(estimate_tokens(str(m.get("content") or "")) for m in messages)
        if est_in > PROVIDER_INPUT_BUDGETS["groq"]:
            # Evita bater em 413/429 no free tier do Groq: vai direto para fallback local
            problem = f"entrada ({est_in} tok) acima do limite Groq ({PROVIDER_INPUT_BUDGETS['groq']})"
            name = ""
    if name:
        from core import cloud

        replies: Iterator[Chunk] = iter(())
        start: List[Chunk] = []
        try:
            replies = cloud.stream(name, messages, num_predict)
            # Espera o primeiro texto: até ali, ainda dá para trocar pelo modelo local sem a pessoa ver pela metade
            for chunk in replies:
                start.append(chunk)
                if chunk.text.strip() or chunk.done:
                    break
            if not any(chunk.text.strip() for chunk in start):
                raise cloud.CloudError(f"o {cloud.PROVIDERS[name].label} mandou uma resposta vazia")
        except cloud.CloudError as exc:
            getattr(replies, "close", lambda: None)()
            problem = str(exc)
            failed_model = cloud.model(name)
            pause_secs = getattr(exc, "retry_after", None) or cloud.PAUSE_SECONDS
            cloud.pause(name, problem, seconds=pause_secs)
            cloud.pause_model(name, failed_model, problem, seconds=pause_secs)
            label = cloud.PROVIDERS[name].label
            _fallback_notice(f"{problem}. Respondo com o modelo local ({config.OLLAMA_MODEL}) e tento o "
                             f"{label} de novo em {cloud.PAUSE_SECONDS // 60} minutos.",
                             f"/brain {name}", f"Voltar ao {label} agora")
            try:
                from ui import events

                options = cloud.fallback_options(name, failed_model, config.OLLAMA_MODEL, problem)
                alts = [opt["model"] for opt in options if opt.get("provider") == name]
                events.emit("state_refresh")
                events.emit(
                    "api_fallback",
                    provider=name,
                    label=label,
                    failed_model=failed_model,
                    reason=problem,
                    quota=cloud.is_quota_error(problem),
                    options=options,
                    alternatives=alts,
                    local_model=config.OLLAMA_MODEL,
                )
            except Exception:
                pass
        else:
            yield from start
            try:
                yield from replies
            except cloud.CloudError as exc:
                # A resposta já apareceu em parte: não dá para trocar no meio, mas a próxima vem do modelo local
                cloud.pause(name, str(exc), seconds=getattr(exc, "retry_after", None))
                raise
            _log_perf(name, cloud.model(name))
            return
    try:
        yield from _stream_local(messages, num_predict)
    except LLMError as exc:
        if problem:
            raise LLMError(f"{problem[0].upper()}{problem[1:]}, e o modelo local também falhou: {exc}") from exc
        raise


def _stream_local(messages: List[Dict[str, Any]], num_predict: int) -> Iterator[Chunk]:
    """Conversa com o Ollama em streaming. Raises LLMError."""
    payload = _payload(messages, stream=True, num_predict=num_predict)
    setup = _setup()
    try:
        with _session.post(config.OLLAMA_URL, json=payload, stream=True, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                data = json.loads(line)
                if data.get("error"):
                    raise LLMError(f"O Ollama interrompeu a resposta: {data['error']}")
                _mark_ready(setup)
                message = data.get("message") or {}
                chunk = Chunk(text=message.get("content") or "", thinking=message.get("thinking") or "")
                if data.get("done"):
                    seconds = (data.get("eval_duration") or 0) / 1e9
                    cached = int(data.get("prompt_eval_cached_count") or 0)
                    load_ms = (data.get("load_duration") or 0) / 1e6
                    chunk.done = True
                    chunk.truncated = data.get("done_reason") == "length"
                    chunk.tokens = data.get("eval_count") or 0
                    chunk.cached_tokens = cached
                    chunk.tokens_per_second = chunk.tokens / seconds if seconds else 0.0
                    _log_perf("local", config.OLLAMA_MODEL, cached_tokens=cached, tokens=chunk.tokens, load_ms=load_ms)
                yield chunk
                if chunk.done:
                    return
    except (requests.exceptions.RequestException, ValueError) as exc:
        raise _friendly_error(exc) from exc


def _fallback_notice(text: str, action: str = "", action_label: str = "") -> None:
    try:
        from ui.render import notice

        notice(text[0].upper() + text[1:], "warn", "·", action, action_label)
    except Exception:  # noqa: BLE001 - sem interface (testes, scripts), o aviso não tem para onde ir
        pass


def complete(messages: List[Dict[str, Any]], num_predict: int = 300) -> str:
    """Gera uma resposta completa, sem streaming (uso interno, como resumos)."""
    return "".join(chunk.text for chunk in stream_chat(messages, num_predict=num_predict)).strip()


def warmup() -> None:
    """
    Carrega o modelo e já processa o system prompt, que fica em cache no Ollama.
    Usa as mesmas opções das chamadas reais; do contrário o aquecimento seria descartado.
    """
    if _cloud():
        return
    messages = [
        {"role": "system", "content": config.build_system_prompt(config.OFFLINE_MODE)},
        {"role": "user", "content": "oi"},
    ]
    setup = _setup()
    try:
        response = _session.post(
            config.OLLAMA_URL, json=_payload(messages, stream=False, think=False, num_predict=1), timeout=TIMEOUT
        )
        if response.ok:
            _mark_ready(setup)
    except requests.exceptions.RequestException:
        pass


def wake() -> None:
    """
    A pessoa abriu a janela, começou a digitar ou a falar: recarrega em segundo plano o modelo, se ele já saiu da RAM
    por falta de uso, e a voz, que leva cerca de 1 s e fica pronta antes da primeira frase da resposta.
    """
    global _last_used
    if config.SPEAK_ENABLED:
        config.piper.preload()
    if time.monotonic() - _last_used > KEEP_ALIVE:
        _last_used = time.monotonic()
        warmup_async()


def unload() -> None:
    """Tira o modelo da RAM ao encerrar o assistente."""
    try:
        requests.post(f"{config.OLLAMA_BASE}/api/generate", json={"model": config.OLLAMA_MODEL, "keep_alive": 0}, timeout=2)
    except requests.exceptions.RequestException:
        pass


def warmup_async() -> None:
    """Aquece o modelo ativo em segundo plano, liberando antes a RAM dos demais."""
    global _last_used
    _last_used = time.monotonic()

    def _run() -> None:
        # Com um serviço na nuvem respondendo, o modelo local sai da RAM
        config.unload_inactive_models(keep_model="" if _cloud() else config.OLLAMA_MODEL)
        warmup()

    threading.Thread(target=_run, daemon=True).start()
