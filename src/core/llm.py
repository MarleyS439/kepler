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


def _has_tools(messages: List[Dict[str, Any]]) -> bool:
    """Detecta se o turno atual inclui definições de ferramentas (onde temperatura baixa melhora JSON)."""
    return any("<tools>" in str(m.get("content") or "") for m in messages if m.get("role") == "system")


def options(num_predict: int = 700, temperature: float = 0.6) -> Dict[str, Any]:
    """Monta as opções de inferência com os parâmetros de carregamento fixos."""
    return {
        "num_ctx": config.NUM_CTX,
        "num_thread": config.NUM_THREAD,
        "temperature": temperature,
        "top_p": 0.9,
        "repeat_penalty": 1.08,
        "num_predict": num_predict,
    }


def _use_llamafile() -> bool:
    return getattr(config, "LOCAL_BACKEND", "ollama") == "llamafile"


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
    if _use_llamafile():
        from core import llamafile

        return llamafile.manager.is_loading()
    return time.monotonic() > _ready_until or _ready_setup != _setup()


def capabilities(model: str = "") -> FrozenSet[str]:
    """O que o modelo sabe fazer, segundo o Ollama. Vazio se o servidor não responder; a resposta fica guardada."""
    if not model and _use_llamafile():
        return frozenset()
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
    if "temperature" not in opts:
        opts["temperature"] = 0.25 if _has_tools(messages) else 0.6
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


def _format_pause(seconds: float) -> str:
    secs = max(1, int(round(min(seconds, 900.0))))
    if secs < 60:
        return f"{secs} segundos"
    mins = max(1, round(secs / 60))
    return f"{mins} minuto" if mins == 1 else f"{mins} minutos"


def stream_chat(messages: List[Dict[str, Any]], num_predict: int = 700) -> Iterator[Chunk]:
    """
    Conversa com o modelo em streaming com cascata automática entre modelos/APIs configurados até chegar no Ollama local.

    - Turnos sensíveis ou modo offline vão direto para o modelo local.
    - Erro de rede pula o restante da nuvem e vai direto para o local.
    - Erro de cota/429, limite de entrada, modelo indisponível ou resposta vazia avança automaticamente para o
      próximo modelo/provedor configurado (ex.: Groq → Groq alt → Gemini → Gemini lite → Ollama local).
    - Fechar o gerador antes do fim encerra a conexão e interrompe a geração.

    Raises:
        LLMError: Servidor indisponível, modelo ausente ou erro durante a geração.
    """
    problem = ""
    primary = _cloud()
    if primary:
        from core import cloud
        from memory.memory import PROVIDER_INPUT_BUDGETS, estimate_tokens

        est_in = sum(estimate_tokens(str(m.get("content") or "")) for m in messages)
        primary_budget = PROVIDER_INPUT_BUDGETS.get(primary)
        primary_over_budget = bool(primary_budget and est_in > primary_budget)
        if primary_over_budget:
            problem = f"entrada ({est_in} tok) acima do limite {cloud.PROVIDERS[primary].label} ({primary_budget})"

        candidates = cloud.cascade_candidates(primary, est_in)
        blocked_providers: set = set()
        last_failed_prov = primary
        last_failed_model = cloud.model(primary)
        last_pause_secs = float(cloud.PAUSE_SECONDS)

        for idx, (cand_prov, cand_model) in enumerate(candidates):
            if cand_prov in blocked_providers:
                continue
            replies: Iterator[Chunk] = iter(())
            start: List[Chunk] = []
            try:
                if cand_prov == primary and cand_model == cloud.model(primary):
                    replies = cloud.stream(cand_prov, messages, num_predict)
                else:
                    replies = cloud.stream(cand_prov, messages, num_predict, model_override=cand_model)
                # Espera o primeiro texto: até ali ainda dá para trocar para a próxima API/modelo sem cortar a resposta
                for chunk in replies:
                    start.append(chunk)
                    if chunk.text.strip() or chunk.done:
                        break
                if not any(chunk.text.strip() for chunk in start):
                    raise cloud.CloudError(f"o {cloud.PROVIDERS[cand_prov].label} mandou uma resposta vazia")
            except cloud.CloudError as exc:
                getattr(replies, "close", lambda: None)()
                problem = str(exc)
                last_failed_prov = cand_prov
                last_failed_model = cand_model
                pause_secs = float(getattr(exc, "retry_after", None) or cloud.PAUSE_SECONDS)
                last_pause_secs = pause_secs
                cloud.pause_model(cand_prov, cand_model, problem, seconds=pause_secs)
                # Falha de rede: não perde tempo dando timeout em outras APIs, vai direto para o local
                if cloud.is_network_error(problem):
                    cloud.pause(cand_prov, problem, seconds=pause_secs)
                    break
                if cloud.is_auth_or_billing_error(problem):
                    cloud.pause(cand_prov, problem, seconds=pause_secs)
                    blocked_providers.add(cand_prov)
                # Pausa o provedor apenas quando não há mais alternativas saudáveis nele nesta cascata
                if not any(p == cand_prov and m != cand_model and not cloud.model_paused(p, m) for p, m in candidates[idx + 1:]):
                    cloud.pause(cand_prov, problem, seconds=pause_secs)
                continue
            else:
                if idx > 0 or primary_over_budget:
                    from_label = cloud.PROVIDERS[primary].label
                    to_label = cloud.PROVIDERS[cand_prov].label
                    reason_prefix = f"{problem}. " if problem else f"O {from_label} falhou. "
                    _fallback_notice(
                        f"{reason_prefix}Fallback automático: respondo com {to_label} ({cand_model}).",
                        f"/brain {cand_prov}", to_label,
                    )
                out_tokens, in_tokens = 0, 0
                for chunk in start:
                    if chunk.done:
                        out_tokens, in_tokens = chunk.tokens, chunk.cached_tokens
                    yield chunk
                try:
                    for chunk in replies:
                        if chunk.done:
                            out_tokens, in_tokens = chunk.tokens, chunk.cached_tokens
                        yield chunk
                except cloud.CloudError as exc:
                    cloud.pause(cand_prov, str(exc), seconds=getattr(exc, "retry_after", None))
                    raise
                _log_perf(cand_prov, cand_model, cached_tokens=in_tokens, tokens=out_tokens)
                return

        if problem:
            label = cloud.PROVIDERS[last_failed_prov].label
            wait_text = _format_pause(last_pause_secs)
            local_name = config.local_model_label()
            _fallback_notice(
                f"{problem}. Respondo com o modelo local ({local_name}) e tento o "
                f"{label} de novo em {wait_text}.",
                f"/brain {last_failed_prov}", f"Voltar ao {label} agora",
            )
            try:
                from ui import events

                options = cloud.fallback_options(last_failed_prov, last_failed_model, local_name, problem)
                alts = [opt["model"] for opt in options if opt.get("provider") == last_failed_prov]
                events.emit("state_refresh")
                events.emit(
                    "api_fallback",
                    provider=last_failed_prov,
                    label=label,
                    failed_model=last_failed_model,
                    reason=problem,
                    quota=cloud.is_quota_error(problem),
                    options=options,
                    alternatives=alts,
                    local_model=local_name,
                )
            except Exception:
                pass
    try:
        yield from _stream_local(messages, num_predict)
    except LLMError as exc:
        if problem:
            raise LLMError(f"{problem[0].upper()}{problem[1:]}, e o modelo local também falhou: {exc}") from exc
        raise


def _stream_local(messages: List[Dict[str, Any]], num_predict: int) -> Iterator[Chunk]:
    """Conversa com o motor local ativo (Ollama ou llamafile) em streaming. Raises LLMError."""
    if _use_llamafile():
        from core import llamafile

        temp = 0.25 if _has_tools(messages) else 0.6
        yield from llamafile.stream_chat(messages, num_predict=num_predict, temperature=temp, repeat_penalty=1.08)
        return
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
    Carrega o modelo local ativo em memória.
    No Ollama, pré-processa o system prompt com as mesmas opções das chamadas reais.
    No llamafile, garante que o servidor local gerenciado suba em segundo plano.
    """
    if _cloud():
        return
    if _use_llamafile():
        from core import llamafile

        try:
            llamafile.manager.ensure_running()
        except LLMError:
            pass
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
    """Tira o modelo local da RAM ao encerrar o assistente."""
    if _use_llamafile():
        from core import llamafile

        llamafile.manager.stop()
        return
    try:
        requests.post(f"{config.OLLAMA_BASE}/api/generate", json={"model": config.OLLAMA_MODEL, "keep_alive": 0}, timeout=2)
    except requests.exceptions.RequestException:
        pass


def warmup_async() -> None:
    """Aquece o modelo ativo em segundo plano, liberando antes a RAM dos demais."""
    global _last_used
    _last_used = time.monotonic()

    def _run() -> None:
        if _use_llamafile():
            if _cloud():
                from core import llamafile

                llamafile.manager.stop()
            else:
                config.unload_inactive_models(keep_model="")
                warmup()
            return
        # Com um serviço na nuvem respondendo, o modelo local sai da RAM
        config.unload_inactive_models(keep_model="" if _cloud() else config.OLLAMA_MODEL)
        warmup()

    threading.Thread(target=_run, daemon=True).start()
