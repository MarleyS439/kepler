"""
Cérebro na nuvem, opcional: Gemini (Google), Claude (Anthropic) ou GPT (OpenAI) no lugar do modelo local.

Só funciona com a chave da própria pessoa, guardada no KWallet. O Ollama continua sendo o padrão e a reserva: sem
chave, no modo offline ou quando o serviço falha, a resposta sai do modelo local. As habilidades funcionam igual,
porque o agente conversa em texto puro (as chamadas de ferramenta vão escritas na resposta).

Custos: o Gemini tem uma cota gratuita; o Claude e o GPT cobram cada mensagem na conta de quem pôs a chave.
"""

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Tuple

import requests

from core import wallet
from core.llm import Chunk, LLMError

TIMEOUT = (5, 45)
# Folga para os modelos que raciocinam antes de responder: o raciocínio sai do mesmo limite de tokens
REASONING_TOKENS = 2048
# Depois de uma falha, o modelo local responde sozinho por este tempo, em vez de tentar o serviço a cada mensagem
PAUSE_SECONDS = 120


class CloudError(LLMError):
    """Falha de um serviço na nuvem, com mensagem pronta para o usuário."""

    def __init__(self, message: str, *, retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ModelGone(CloudError):
    """O modelo escolhido saiu do ar ou não existe mais para esta conta. 'suggested' é o que o serviço indica no lugar."""

    def __init__(self, message: str, suggested: str = "") -> None:
        super().__init__(message)
        self.suggested = suggested


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    company: str
    env: str
    # Modelos preferidos, do melhor custo-benefício para trás; o primeiro que a conta tiver é o escolhido
    preferred: Tuple[str, ...]
    free: bool
    keys_url: str


PROVIDERS: Dict[str, Provider] = {
    "gemini": Provider("gemini", "Gemini", "Google", "GEMINI_API_KEY",
                       ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3-flash", "gemini-flash-latest", "gemini-2.5-flash"),
                       True,
                       "https://aistudio.google.com/apikey"),
    "claude": Provider("claude", "Claude", "Anthropic", "ANTHROPIC_API_KEY",
                       ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-haiku-4-5", "claude-sonnet-4-5"), False,
                       "https://console.anthropic.com/settings/keys"),
    "openai": Provider("openai", "GPT", "OpenAI", "OPENAI_API_KEY",
                       ("gpt-5-mini", "gpt-5.1-mini", "gpt-4.1-mini", "gpt-4o-mini"), False,
                       "https://platform.openai.com/api-keys"),
    "groq": Provider("groq", "Groq", "Groq", "GROQ_API_KEY",
                     ("qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3-32b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant"),
                     True,
                     "https://console.groq.com/keys"),
}
ALIASES = {"gpt": "openai", "chatgpt": "openai", "anthropic": "claude", "google": "gemini"}
# Modelos que não servem para conversa (voz, imagem, embeddings...)
_NOT_CHAT = ("tts", "image", "audio", "live", "embed", "realtime", "transcribe", "search", "vision", "aqa", "imagen", "veo")

_keys: Dict[str, Optional[str]] = {}
# Modelos de conversa de cada conta, lidos uma vez por sessão
_models: Dict[str, List[str]] = {}
# Até quando cada serviço fica de lado depois de falhar, e por quê
_paused: Dict[str, Tuple[float, str]] = {}
# Até quando um modelo específico de um provedor falhou (ex.: 429 só em gemini-2.5-flash)
_model_paused: Dict[Tuple[str, str], Tuple[float, str]] = {}
# Modelos que o serviço disse que saíram do ar, nesta sessão: a lista de modelos da conta ainda pode mostrá-los
_gone: Dict[str, set] = {}


def provider(name: str) -> Optional[Provider]:
    name = (name or "").strip().lower()
    return PROVIDERS.get(ALIASES.get(name, name))


def _wallet_key(name: str) -> str:
    return f"api-{name}"


def key(name: str) -> str:
    """A chave do serviço: do ambiente ou do KWallet (lida uma vez por sessão). Vazio se não houver."""
    info = PROVIDERS[name]
    from_env = os.getenv(info.env, "").strip()
    if from_env:
        return from_env
    if name not in _keys:
        _keys[name] = (wallet.read(_wallet_key(name)) or "").strip() or None
    return _keys[name] or ""


def key_source(name: str) -> str:
    """De onde vem a chave: "env" (variável de ambiente), "wallet" (KWallet) ou vazio, se não houver."""
    if os.getenv(PROVIDERS[name].env, "").strip():
        return "env"
    return "wallet" if key(name) else ""


def key_hint(name: str) -> str:
    """O final da chave ("…a1b2"), para a pessoa reconhecer qual está guardada sem expor o resto."""
    value = key(name)
    return f"…{value[-4:]}" if len(value) >= 12 else ("…" if value else "")


def save_key(name: str, value: str) -> None:
    """Guarda a chave no KWallet e confere que ela ficou lá. Raises wallet.WalletError."""
    wallet.write(_wallet_key(name), value)
    if (wallet.read(_wallet_key(name)) or "").strip() != value:
        raise wallet.WalletError("o KWallet aceitou a gravação, mas a chave não ficou lá")
    _keys[name] = value
    _paused.pop(name, None)


def forget_key(name: str) -> bool:
    _keys[name] = None
    _models.pop(name, None)
    _paused.pop(name, None)
    return wallet.remove(_wallet_key(name))


def configured() -> List[str]:
    """Serviços com chave."""
    return [name for name in PROVIDERS if key(name)]


def active() -> str:
    """O serviço escolhido para responder, ou vazio quando é o modelo local."""
    from config import config

    name = config.BRAIN
    if name == "local" or name not in PROVIDERS or config.OFFLINE_MODE:
        return ""
    return name if key(name) else ""


NATIVE_SEARCH_PROVIDERS = frozenset({"gemini", "claude"})
# Provedores cuja ferramenta de busca nativa (ex.: google_search grounding) falhou por cota/recusa nesta sessão
_native_search_unavailable: set = set()


def answering() -> str:
    """O serviço que responde agora: o escolhido, a não ser que tenha falhado há pouco (aí é o modelo local)."""
    name = active()
    return "" if name and paused(name) else name


def has_native_search() -> bool:
    """Indica se o serviço na nuvem ativo já pesquisa na internet por conta própria."""
    from config import config

    if config.KONSTELA_MODE:
        return False
    name = answering()
    return bool(name in NATIVE_SEARCH_PROVIDERS and name not in _native_search_unavailable)


def pause(name: str, reason: str, seconds: Optional[float] = None) -> None:
    """Põe o serviço de lado depois de uma falha (respeitando Retry-After quando presente)."""
    duration = float(seconds) if seconds and seconds > 0 else float(PAUSE_SECONDS)
    _paused[name] = (time.monotonic() + min(duration, 900.0), reason)


def paused(name: str) -> str:
    """O motivo da pausa, se o serviço falhou há pouco; vazio se ele pode responder."""
    until, reason = _paused.get(name, (0.0, ""))
    if time.monotonic() >= until:
        _paused.pop(name, None)
        return ""
    return reason


def resume(name: str) -> None:
    _paused.pop(name, None)
    for key_pair in [k for k in _model_paused if k[0] == name]:
        _model_paused.pop(key_pair, None)


def pause_model(name: str, chosen: str, reason: str, seconds: float = PAUSE_SECONDS) -> None:
    """Registra falha/cota de um modelo específico na sessão para não sugeri-lo logo em seguida."""
    if name and chosen:
        _model_paused[(name, chosen)] = (time.monotonic() + seconds, reason)


def model_paused(name: str, chosen: str) -> str:
    """Motivo da pausa do modelo específico, ou vazio se liberado."""
    until, reason = _model_paused.get((name, chosen), (0.0, ""))
    if time.monotonic() >= until:
        _model_paused.pop((name, chosen), None)
        return ""
    return reason


def is_network_error(reason: str) -> bool:
    """Falha de rede/conexão (quando não adianta tentar outras APIs na nuvem)."""
    low = (reason or "").lower()
    return any(tok in low for tok in ("não respondeu", "conexão com o serviço caiu", "connectionerror", "timeout"))


def is_auth_or_billing_error(reason: str) -> bool:
    """Erro de chave ou crédito (invalida apenas o mesmo provedor, não os demais)."""
    low = (reason or "").lower()
    return any(tok in low for tok in ("recusou a chave", "falta a chave", "sem crédito", "billing", "credit"))


def cascade_candidates(
    primary: str,
    est_tokens: int,
    *,
    max_candidates: int = 4,
) -> List[Tuple[str, str]]:
    """
    Monta a cadeia automática de tentativas na nuvem antes de cair no Ollama local:
      1) modelo atual do provedor escolhido;
      2) até 1 modelo alternativo leve do mesmo provedor (ex.: qwen3.8-27b -> gpt-oss-20b);
      3) demais provedores configurados (cota independente), cada um com seu modelo preferido/atual.
    """
    from memory.memory import PROVIDER_INPUT_BUDGETS

    candidates: List[Tuple[str, str]] = []
    seen: set = set()

    def _add(prov: str, mdl: str) -> None:
        if not prov or not mdl or (prov, mdl) in seen or len(candidates) >= max_candidates:
            return
        budget = PROVIDER_INPUT_BUDGETS.get(prov)
        if budget and est_tokens > budget:
            return
        if model_paused(prov, mdl):
            return
        seen.add((prov, mdl))
        candidates.append((prov, mdl))

    def _alt_model(prov: str, current: str) -> str:
        pool = models(prov) or list(PROVIDERS[prov].preferred)
        gone = _gone.get(prov, set())
        alts = [
            m for m in pool
            if m and m != current and m not in gone
            and not model_paused(prov, m)
            and not any(noise in m.lower() for noise in _NOISE_MODEL_WORDS)
        ]
        if not alts:
            return ""
        alts.sort(key=lambda m: _fallback_score(prov, m, quota_err=True))
        return alts[0]

    # 1) Provedor principal (modelo atual + 1 alternativa do mesmo provedor)
    if primary in PROVIDERS and not paused(primary):
        cur = model(primary)
        _add(primary, cur)
        alt = _alt_model(primary, cur)
        if alt:
            _add(primary, alt)

    # 2) Outros provedores configurados com chave válida e não pausados
    for other in configured():
        if other == primary or paused(other):
            continue
        cur = model(other)
        _add(other, cur)
        alt = _alt_model(other, cur)
        if alt:
            _add(other, alt)

    return candidates


def is_quota_error(reason: str) -> bool:
    """Identifica falhas de cota/limite de taxa para priorizar alternativas com cota separada."""
    low = (reason or "").lower()
    return any(tok in low for tok in ("429", "cota", "limite", "esperar", "quota", "resource_exhausted", "rate_limit", "rate limit", "too many"))


_NOISE_MODEL_WORDS = ("gemma", "-exp", "experimental", "-thinking", "deep-research", "robotics", "computer-use", "learnlm")


def _fallback_score(name: str, model_id: str, quota_err: bool) -> Tuple[int, int, int, str]:
    """Ordena alternativas de fallback na nuvem (menor tupla = melhor opção)."""
    low = model_id.lower()
    preferred = PROVIDERS[name].preferred
    pref_idx = preferred.index(model_id) if model_id in preferred else 99
    is_lite = any(tok in low for tok in ("flash-lite", "-lite", "-mini", "haiku"))
    is_fast = any(tok in low for tok in ("flash", "haiku", "mini", "sonnet"))
    is_preview = "preview" in low or bool(re.search(r"-\d{3}$", low))
    ver = 0
    m_ver = re.search(r"(\d+(?:\.\d+)?)", low)
    if m_ver:
        try:
            ver = -int(float(m_ver.group(1)) * 10)
        except ValueError:
            ver = 0
    if quota_err:
        # Em erro de cota/limite, modelos leves/rápidos costumam ter cota maior e separada
        tier = 0 if is_lite else (1 if is_fast else 2)
        return (tier, ver, 1 if is_preview else 0, model_id)
    return (0 if pref_idx < 99 else 1, pref_idx, ver + (1 if is_preview else 0), model_id)


def fallback_options(failed_provider: str, failed_model: str, local_model: str, reason: str = "") -> List[Dict[str, Any]]:
    """
    Monta as opções ordenadas de fallback para exibir na interface:
    1) Ollama local sempre como fallback padrão;
    2) Melhor alternativa na nuvem destacada (outro provedor ativo ou modelo com mais cota);
    3) Outras alternativas compatíveis (até 3 na nuvem).
    """
    quota_err = is_quota_error(reason)
    low_reason = (reason or "").lower()
    same_provider_blocked = any(tok in low_reason for tok in ("recusou a chave", "falta a chave", "sem crédito", "billing", "credit"))

    cloud_items: List[Dict[str, Any]] = []
    seen: set = set()

    # 1) Outros provedores já configurados e disponíveis têm cota totalmente independente
    for other in configured():
        if other == failed_provider or paused(other):
            continue
        other_model = model(other)
        if not other_model or model_paused(other, other_model) or (other, other_model) in seen:
            continue
        seen.add((other, other_model))
        cloud_items.append({
            "provider": other,
            "model": other_model,
            "label": f"{PROVIDERS[other].label} · {other_model}",
            "badge": "Melhor alternativa",
            "reason": "Outro provedor configurado (cota independente) · Troca e reinicia",
            "is_default": False,
            "recommended": False,
        })

    # 2) Modelos alternativos no mesmo provedor (se a chave/crédito for válido)
    if failed_provider in PROVIDERS and not same_provider_blocked:
        pool = models(failed_provider) or list(PROVIDERS[failed_provider].preferred)
        gone = _gone.get(failed_provider, set())
        filtered = [
            m for m in pool
            if m and m != failed_model and m not in gone
            and not model_paused(failed_provider, m)
            and not any(noise in m.lower() for noise in _NOISE_MODEL_WORDS)
        ]
        filtered.sort(key=lambda m: _fallback_score(failed_provider, m, quota_err))
        info = PROVIDERS[failed_provider]
        for alt in filtered:
            if (failed_provider, alt) in seen:
                continue
            seen.add((failed_provider, alt))
            low_alt = alt.lower()
            why = (
                "Modelo leve com maior cota · Troca e reinicia"
                if quota_err and any(tok in low_alt for tok in ("lite", "mini", "haiku", "flash"))
                else "Modelo alternativo · Troca e reinicia"
            )
            cloud_items.append({
                "provider": failed_provider,
                "model": alt,
                "label": f"{info.label} · {alt}",
                "badge": "Alternativa",
                "reason": why,
                "is_default": False,
                "recommended": False,
            })
            if len(cloud_items) >= 3:
                break

    cloud_items = cloud_items[:3]
    if cloud_items:
        cloud_items[0]["recommended"] = True
        cloud_items[0]["badge"] = "Melhor alternativa"

    options: List[Dict[str, Any]] = []
    if local_model:
        options.append({
            "provider": "local",
            "model": local_model,
            "label": f"Ollama local · {local_model}",
            "badge": "Fallback padrão",
            "reason": "LLM local sem limite de cota · Padrão automático (clique para fixar e reiniciar)",
            "is_default": True,
            "recommended": not cloud_items,
        })
    options.extend(cloud_items)
    return options


def model(name: str) -> str:
    from config import config

    return config.BRAIN_MODELS.get(name) or PROVIDERS[name].preferred[0]


def set_model(name: str, chosen: str) -> None:
    """Escolhe o modelo do serviço, sem mudar quem responde."""
    from config import config
    from core import settings

    config.BRAIN_MODELS[name] = chosen
    settings.save(brain_models=config.BRAIN_MODELS)
    _paused.pop(name, None)
    _model_paused.pop((name, chosen), None)


def label(name: str = "") -> str:
    """Como o cérebro aparece na barra: "claude-haiku-5-5 · Claude"."""
    name = name or active()
    return f"{model(name)} · {PROVIDERS[name].label}" if name else ""


def models(name: str) -> List[str]:
    """Modelos da conta para escolher: os preferidos primeiro, o atual sempre presente. Vazio se ainda não foram lidos."""
    found = _models.get(name)
    if found is None:
        return []
    preferred = [m for m in PROVIDERS[name].preferred if m in found]
    listed = preferred + sorted(set(found) - set(preferred))
    current = model(name)
    return listed if current in listed else [current, *listed]


def models_loaded(name: str) -> bool:
    return name in _models


def load_models(name: str) -> List[str]:
    """Lê os modelos da conta (de graça) e guarda para a sessão. Sem chave ou com erro, guarda a lista vazia."""
    value = key(name)
    try:
        _models[name] = list_models(name, value) if value else []
    except CloudError:
        _models[name] = []
    return models(name)


# ---- chaves e modelos


def _get(url: str, headers: Dict[str, str]) -> requests.Response:
    try:
        return requests.get(url, headers=headers, timeout=15)
    except requests.exceptions.RequestException as exc:
        raise CloudError(f"não consegui falar com o serviço ({exc.__class__.__name__})") from None


def list_models(name: str, value: str) -> List[str]:
    """Modelos de conversa da conta. Listar não gasta cota nem custa nada. Raises CloudError (chave recusada)."""
    if name == "gemini":
        response = _get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000", {"x-goog-api-key": value})
        found = [m["name"].removeprefix("models/") for m in _json(response).get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
    elif name == "claude":
        response = _get("https://api.anthropic.com/v1/models?limit=1000", _claude_headers(value))
        found = [m["id"] for m in _json(response).get("data", [])]
    elif name == "groq":
        response = _get("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {value}"})
        found = [m["id"] for m in _json(response).get("data", [])
                 if not any(w in m.get("id", "").lower() for w in ("whisper", "guard", "orpheus"))]
    else:
        response = _get("https://api.openai.com/v1/models", {"Authorization": f"Bearer {value}"})
        found = [m["id"] for m in _json(response).get("data", []) if m.get("id", "").startswith(("gpt-", "o", "chatgpt"))]
    if response.status_code in (400, 401, 403):
        raise CloudError("a chave foi recusada")
    if not response.ok:
        raise CloudError(f"o serviço respondeu com erro ({response.status_code})")
    return [m for m in found if not any(word in m for word in _NOT_CHAT)]


def connect(name: str, value: str) -> str:
    """Confere a chave, guarda no KWallet e escolhe o modelo. Devolve o modelo. Raises CloudError ou wallet.WalletError."""
    from config import config
    from core import settings

    found = list_models(name, value)
    save_key(name, value)
    _models[name] = found
    current = config.BRAIN_MODELS.get(name)
    if not current or (found and current not in found):
        config.BRAIN_MODELS[name] = choose_model(name, found)
        settings.save(brain_models=config.BRAIN_MODELS)
    return config.BRAIN_MODELS[name]


def disconnect(name: str) -> bool:
    """Apaga a chave do KWallet; se o serviço respondia, volta ao modelo local."""
    from config import config

    if config.BRAIN == name:
        config.set_brain("local")
    return forget_key(name)


def choose_model(name: str, models: List[str]) -> str:
    """O melhor modelo da lista de preferência que a conta tem; uma versão datada também vale."""
    models = [m for m in models if m not in _gone.get(name, set())]
    for wanted in PROVIDERS[name].preferred:
        if wanted in models:
            return wanted
        dated = sorted((m for m in models if m.startswith(f"{wanted}-") and "preview" not in m), reverse=True)
        if dated:
            return dated[0]
    return models[0] if models else PROVIDERS[name].preferred[0]


def _json(response: requests.Response) -> Dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


# ---- conversa


def _split(messages: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, str]]]:
    """
    Instruções iniciais e turnos alternados, como o Claude e o Gemini exigem: schemas de ferramentas (# Tools) e
    resumos de conversa vão para systemInstruction/system; demais lembretes pontuais viram contexto no turno do usuário.
    """
    system: List[str] = []
    turns: List[Dict[str, str]] = []
    for message in messages:
        role, content = message["role"], str(message.get("content") or "")
        if not content.strip():
            continue
        if role == "system" and (
            not turns
            or content.lstrip().startswith(("# Tools", "[RESUMO DA CONVERSA", "[ASSUNTOS ANTERIORES"))
        ):
            system.append(content)
            continue
        if role == "system":
            role, content = "user", f"[Instruções do sistema]\n{content}"
        role = "assistant" if role == "assistant" else "user"
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += f"\n\n{content}"
        else:
            turns.append({"role": role, "content": content})
    if not turns or turns[0]["role"] != "user":
        turns.insert(0, {"role": "user", "content": "(início da conversa)"})
    return "\n\n".join(system), turns


def _events(response: requests.Response) -> Iterator[Dict[str, Any]]:
    """
    Os objetos JSON de uma resposta em Server-Sent Events.

    Raises:
        CloudError: A conexão caiu ou demorou demais no meio da resposta.
    """
    try:
        # Bytes decodificados aqui: SSE é sempre UTF-8, e sem charset no cabeçalho o requests supõe ISO-8859-1 para
        # text/event-stream (o "é" virava "Ã©"). Cada linha termina num \n, que nunca corta um caractere UTF-8 ao meio
        for raw in response.iter_lines():
            line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            try:
                yield json.loads(data)
            except ValueError:
                continue
    except requests.exceptions.RequestException as exc:
        raise CloudError(f"a conexão com o serviço caiu no meio da resposta ({exc.__class__.__name__})") from None


def _parse_retry_after(headers: Any) -> Optional[float]:
    if not headers:
        return None
    for key_name in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        val = headers.get(key_name)
        if not val:
            continue
        raw = str(val).strip().lower()
        m = re.match(r"^(\d+(?:\.\d+)?)\s*(ms|s)?$", raw)
        if m:
            num = float(m.group(1))
            return max(1.0, num / 1000.0 if m.group(2) == "ms" else num)
        # Durações compostas enviadas pelo Groq (ex.: "2h9m36s", "57m36s", "1m12.5s")
        parts = re.findall(r"(\d+(?:\.\d+)?)(h|m(?!s)|s|ms)", raw)
        if parts and "".join(f"{n}{u}" for n, u in parts) == raw:
            units = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}
            total = sum(float(n) * units[u] for n, u in parts)
            return max(1.0, total)
    return None


def _raise_for(response: requests.Response, info: Provider) -> None:
    if response.ok:
        return
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get("error") if isinstance(body, dict) else None
    message = (error.get("message") if isinstance(error, dict) else str(error or "")) or response.reason
    low = message.lower()
    if response.status_code == 429 or any(tok in low for tok in ("quota", "resource_exhausted", "rate_limit", "rate limit")):
        retry_after = _parse_retry_after(getattr(response, "headers", None))
        raise CloudError(
            f"o {info.label} pediu para esperar (limite de uso ou cota): {message[:160]}",
            retry_after=retry_after,
        )
    if response.status_code in (401, 403):
        raise CloudError(f"o {info.label} recusou a chave")
    if response.status_code == 404 or "no longer available" in message.lower():
        suggested = re.search(r"\buse (?:models/)?([\w.-]+-[\w.-]*\d[\w.-]*)", message)
        raise ModelGone(f"o {info.label} tirou do ar o modelo escolhido: {message[:160]}", suggested[1].rstrip(".") if suggested else "")
    if response.status_code == 402 or "credit" in message.lower() or "billing" in message.lower():
        raise CloudError(f"a conta do {info.label} está sem crédito")
    raise CloudError(f"o {info.label} respondeu com erro {response.status_code}: {message[:200]}")


def _post(url: str, headers: Dict[str, str], body: Dict[str, Any], info: Provider) -> requests.Response:
    try:
        response = requests.post(url, headers=headers, json=body, stream=True, timeout=TIMEOUT)
    except requests.exceptions.RequestException as exc:
        raise CloudError(f"o {info.label} não respondeu ({exc.__class__.__name__})") from None
    if not response.ok:
        # A resposta de erro não vem em streaming: dá para ler inteira
        response.raw.decode_content = True
        _raise_for(response, info)
    return response


def _claude_headers(value: str) -> Dict[str, str]:
    return {"x-api-key": value, "anthropic-version": "2023-06-01", "content-type": "application/json"}


def stream(
    name: str,
    messages: List[Dict[str, Any]],
    num_predict: int = 700,
    temperature: float = 0.25,
    *,
    model_override: Optional[str] = None,
) -> Iterator[Chunk]:
    """
    Conversa em streaming com o serviço. Se o modelo escolhido saiu do ar, troca pelo melhor que a conta ainda tem e
    tenta de novo uma vez (o erro chega antes de qualquer texto). Raises CloudError.
    """
    try:
        yield from _stream(name, messages, num_predict, temperature, model_override=model_override)
    except ModelGone as gone:
        if model_override:
            raise
        replacement = replace_model(name, gone.suggested)
        if not replacement:
            raise
        from core.llm import _fallback_notice

        _fallback_notice(f"o {PROVIDERS[name].label} tirou do ar o modelo que estava em uso; passei para o {replacement}.")
        yield from _stream(name, messages, num_predict, temperature)


def replace_model(name: str, suggested: str = "") -> str:
    """Marca o modelo atual como fora do ar e escolhe outro (o indicado pelo serviço, se a conta tem). Vazio se não há."""
    dead = model(name)
    _gone.setdefault(name, set()).add(dead)
    available = [m for m in (_models.get(name) or load_models(name)) if m not in _gone[name]]
    replacement = suggested if suggested and suggested not in _gone[name] and (not available or suggested in available) else \
        (choose_model(name, available) if available else "")
    if not replacement or replacement == dead:
        return ""
    set_model(name, replacement)
    return replacement


def _stream(
    name: str,
    messages: List[Dict[str, Any]],
    num_predict: int,
    temperature: float,
    *,
    model_override: Optional[str] = None,
) -> Iterator[Chunk]:
    from core.privacy import scrub_messages

    info, value = PROVIDERS[name], key(name)
    chosen = model_override or model(name)
    if not value:
        raise CloudError(f"falta a chave do {info.label}")
    # Nunca envia tokens/chaves/passwords em texto claro para APIs externas
    messages = scrub_messages(messages)
    if name == "claude":
        yield from _claude(info, value, chosen, messages, num_predict, temperature)
    elif name == "gemini":
        yield from _gemini(info, value, chosen, messages, num_predict, temperature)
    elif name == "groq":
        yield from _openai(info, value, chosen, messages, num_predict, temperature,
                           base_url="https://api.groq.com/openai/v1")
    else:
        yield from _openai(info, value, chosen, messages, num_predict, temperature)


def _post_optional_tools(url: str, headers: Dict[str, str], body: Dict[str, Any], info: Provider) -> requests.Response:
    """Envia com busca web nativa/cache; se o modelo/conta recusar campo opcional (400) ou cota de search (429), tenta sem ele."""
    try:
        return _post(url, headers, body, info)
    except CloudError as exc:
        msg = str(exc)
        if "erro 400" not in msg and not ("tools" in body and is_quota_error(msg)):
            raise
        fallback = {k: v for k, v in body.items() if k != "tools"}
        if isinstance(fallback.get("system"), list):
            fallback["system"] = "\n\n".join(part.get("text", "") for part in fallback["system"] if isinstance(part, dict))
        if fallback == body:
            raise
        resp = _post(url, headers, fallback, info)
        if "tools" in body and is_quota_error(msg):
            _native_search_unavailable.add(info.name)
        return resp


def _claude(info: Provider, value: str, chosen: str, messages: List[Dict[str, Any]], num_predict: int,
            temperature: float) -> Iterator[Chunk]:
    system, turns = _split(messages)
    body: Dict[str, Any] = {
        "model": chosen, "max_tokens": num_predict, "messages": turns, "stream": True,
        "temperature": temperature, "tools": [{"type": "web_search_20250305", "name": "web_search"}],
    }
    if system:
        body["system"] = (
            [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
            if len(system) >= 2000
            else system
        )
    tokens, truncated = 0, False
    with _post_optional_tools("https://api.anthropic.com/v1/messages", _claude_headers(value), body, info) as response:
        for event in _events(response):
            kind = event.get("type")
            if kind == "content_block_delta" and event.get("delta", {}).get("type") == "text_delta":
                yield Chunk(text=event["delta"].get("text", ""))
            elif kind == "message_delta":
                tokens = (event.get("usage") or {}).get("output_tokens", tokens)
                truncated = (event.get("delta") or {}).get("stop_reason") == "max_tokens"
            elif kind == "error":
                raise CloudError(f"o Claude interrompeu a resposta: {(event.get('error') or {}).get('message', '')}")
    yield Chunk(done=True, truncated=truncated, tokens=tokens)


def _gemini(info: Provider, value: str, chosen: str, messages: List[Dict[str, Any]], num_predict: int,
            temperature: float) -> Iterator[Chunk]:
    from config import config

    system, turns = _split(messages)
    body: Dict[str, Any] = {
        "contents": [{"role": "model" if t["role"] == "assistant" else "user", "parts": [{"text": t["content"]}]} for t in turns],
        # Os modelos novos do Gemini raciocinam antes de responder, e isso sai do mesmo limite
        "generationConfig": {"maxOutputTokens": num_predict + REASONING_TOKENS, "temperature": temperature},
    }
    # No Konstela a busca web usa as ferramentas reais do navegador; evita gastar cota separada de Search Grounding
    if not config.KONSTELA_MODE and info.name not in _native_search_unavailable:
        body["tools"] = [{"google_search": {}}]
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{chosen}:streamGenerateContent?alt=sse"
    tokens, truncated = 0, False
    with _post_optional_tools(url, {"x-goog-api-key": value}, body, info) as response:
        for event in _events(response):
            if event.get("error"):
                err = event["error"]
                err_msg = (err.get("message") if isinstance(err, dict) else str(err)) or "erro no stream"
                err_code = err.get("code") if isinstance(err, dict) else None
                low_err = err_msg.lower()
                if err_code == 429 or "quota" in low_err or "resource_exhausted" in low_err or "rate" in low_err:
                    raise CloudError(f"o {info.label} pediu para esperar (limite de uso ou cota): {err_msg[:160]}")
                raise CloudError(f"o {info.label} interrompeu a resposta: {err_msg[:160]}")
            candidate = (event.get("candidates") or [{}])[0]
            for part in (candidate.get("content") or {}).get("parts") or []:
                if part.get("thought") and part.get("text"):
                    yield Chunk(thinking=part["text"])
                elif part.get("text"):
                    yield Chunk(text=part["text"])
            if candidate.get("finishReason"):
                truncated = candidate["finishReason"] == "MAX_TOKENS"
                if candidate["finishReason"] in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
                    yield Chunk(text="O Gemini se recusou a responder isso.")
            tokens = (event.get("usageMetadata") or {}).get("candidatesTokenCount", tokens)
    yield Chunk(done=True, truncated=truncated, tokens=tokens)


def _reasons(chosen: str) -> bool:
    """Modelos que raciocinam antes de responder (gpt-5, o1, o3, o4, gpt-oss): gastam tokens pensando."""
    return chosen.startswith(("gpt-5", "o1", "o3", "o4", "openai/gpt-oss"))


def _openai(info: Provider, value: str, chosen: str, messages: List[Dict[str, Any]], num_predict: int,
            temperature: float, *, base_url: str = "https://api.openai.com/v1") -> Iterator[Chunk]:
    body: Dict[str, Any] = {"model": chosen, "stream": True, "stream_options": {"include_usage": True},
                            "messages": [{"role": m["role"], "content": str(m.get("content") or "")} for m in messages
                                         if m["role"] in ("system", "user", "assistant")]}
    if _reasons(chosen):
        body.update(max_completion_tokens=num_predict + REASONING_TOKENS, reasoning_effort="low")
    else:
        body.update(max_completion_tokens=num_predict, temperature=temperature)
    headers = {"Authorization": f"Bearer {value}"}
    tokens, prompt_tokens, truncated = 0, 0, False
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    try:
        response = _post(endpoint, headers, body, info)
    except CloudError as exc:
        # Modelo que não aceita o nível de raciocínio: tenta sem ele
        if "reasoning_effort" not in str(exc):
            raise
        body.pop("reasoning_effort")
        response = _post(endpoint, headers, body, info)
    with response:
        for event in _events(response):
            for choice in event.get("choices") or []:
                text = (choice.get("delta") or {}).get("content")
                if text:
                    yield Chunk(text=text)
                if choice.get("finish_reason"):
                    truncated = choice["finish_reason"] == "length"
            if event.get("usage"):
                tokens = event["usage"].get("completion_tokens", tokens)
                prompt_tokens = event["usage"].get("prompt_tokens", prompt_tokens)
    yield Chunk(done=True, truncated=truncated, tokens=tokens, cached_tokens=prompt_tokens)
