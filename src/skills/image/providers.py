"""
Onde as imagens são geradas, sempre de graça.

- Cloudflare Workers AI (FLUX.1 schnell): a melhor qualidade, 1024×1024, em poucos segundos. Precisa de uma
  conta gratuita e de um token; o plano gratuito dá 10.000 "neurons" por dia e, passando disso, só falha até o
  dia seguinte, sem cobrar.
- Pollinations: sem conta nem chave. Sem cadastro entrega até 768×768, com a marca do serviço num canto e
  qualidade menor. Fica como reserva.
"""

import datetime
import json
import os
import re
import random
import time
import urllib.parse
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import requests

from config.paths import BASE_DIR
from core import wallet

# Conta e token ficam no KWallet (pasta "Kepler"), nunca em arquivo
WALLET_KEY = "cloudflare"
_cached: Optional[Tuple[str, str]] = None

# Cota gratuita da Cloudflare: neurons por dia, zerados às 00:00 UTC
DAILY_NEURONS = 10_000
# Soma dos neurons que as respostas informaram hoje (não é segredo: só o dia e um número)
USAGE_FILE = BASE_DIR / "cloudflare_uso.json"
GRAPHQL_URL = "https://api.cloudflare.com/client/v4/graphql"
_ACCOUNT_QUERY = """query($a: String!, $d: Time!) { viewer { accounts(filter: {accountTag: $a}) {
  aiInferenceAdaptiveGroups(filter: {datetime_geq: $d}, limit: 100) { sum { totalNeurons } } } } }"""
# Total da conta consultado há pouco: (momento, total ou None quando o token não pode ler as análises)
_remote: Optional[Tuple[float, Optional[float]]] = None
REMOTE_SECONDS = 60
CLOUDFLARE_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/flux-1-schnell"
POLLINATIONS_URL = "https://image.pollinations.ai/prompt/{prompt}"
# Passos do FLUX.1 schnell: 4 é o padrão, 8 o máximo. Cada imagem de 4 passos gasta uns 173 dos 10.000 neurons do dia.
STEPS = int(os.getenv("KEPLER_IMAGE_STEPS", "4"))


class ProviderError(RuntimeError):
    """Falha de um serviço. 'kind': auth (token recusado), limit (cota do dia), blocked (pedido recusado) ou other."""

    def __init__(self, message: str, kind: str = "other", retry: float = 0.0) -> None:
        super().__init__(message)
        self.kind = kind
        # Segundos até poder tentar de novo, quando o serviço diz
        self.retry = retry


def credentials() -> Optional[Tuple[str, str]]:
    """Conta e token da Cloudflare: do ambiente (CLOUDFLARE_ACCOUNT_ID e CLOUDFLARE_API_TOKEN) ou do KWallet."""
    global _cached
    account, token = os.getenv("CLOUDFLARE_ACCOUNT_ID", ""), os.getenv("CLOUDFLARE_API_TOKEN", "")
    if account and token:
        return account, token
    if _cached is None:
        try:
            data: Dict[str, str] = json.loads(wallet.read(WALLET_KEY) or "{}")
        except ValueError:
            data = {}
        if data.get("account") and data.get("token"):
            _cached = (data["account"], data["token"])
    return _cached


def verify(account: str, token: str) -> str:
    """Confere a conta e o token com uma chamada que não gasta a cota. Vazio se deu certo; senão, o motivo."""
    if not re.fullmatch(r"[0-9a-f]{32}", account):
        return "o ID da conta tem 32 letras e números (de 0 a 9 e de a até f); ele aparece na página do Workers AI"
    # Tokens de usuário e tokens da conta são conferidos em endereços diferentes
    for url in ("https://api.cloudflare.com/client/v4/user/tokens/verify",
                f"https://api.cloudflare.com/client/v4/accounts/{account}/tokens/verify"):
        try:
            response = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=10)
        except requests.exceptions.RequestException:
            return "não consegui falar com a Cloudflare para conferir o token"
        if response.ok and (response.json() if "json" in response.headers.get("content-type", "") else {}).get("success"):
            return ""
    return "a Cloudflare não reconheceu esse token"


def save_credentials(account: str, token: str) -> None:
    """Guarda no KWallet. Raises wallet.WalletError."""
    global _cached, _remote
    wallet.write(WALLET_KEY, json.dumps({"account": account, "token": token}))
    _cached, _remote = (account, token), None


def forget_credentials() -> bool:
    global _cached, _remote
    _cached, _remote = None, None
    return wallet.remove(WALLET_KEY)


# ---- cota do dia


@dataclass
class Quota:
    used: float
    # "conta": total real da conta (análises da Cloudflare); "kepler": só o que o Kepler gerou hoje
    source: str
    per_image: float

    @property
    def left(self) -> int:
        """Imagens que ainda cabem na cota de hoje."""
        return max(0, int((DAILY_NEURONS - self.used) // max(self.per_image, 1)))

    @property
    def percent(self) -> int:
        return min(100, round(100 * self.used / DAILY_NEURONS))


def _today() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def reset_time() -> str:
    """Hora local em que a cota zera (00:00 UTC; no Brasil, 21:00)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    midnight = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone().strftime("%H:%M")


def _load_usage() -> Dict[str, float]:
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and data.get("day") == _today() else {}


def record(neurons: float) -> None:
    """Soma os neurons de uma imagem à conta de hoje."""
    usage = _load_usage()
    usage.update(day=_today(), neurons=float(usage.get("neurons", 0)) + neurons, last=neurons)
    USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    USAGE_FILE.write_text(json.dumps(usage), encoding="utf-8")


def mark_exhausted() -> None:
    """A Cloudflare disse que a cota acabou: a conta de hoje fica cheia."""
    usage = _load_usage()
    record(max(0.0, DAILY_NEURONS - float(usage.get("neurons", 0))))


def account_usage(account: str, token: str) -> Optional[float]:
    """Neurons gastos hoje na conta inteira, pelas análises da Cloudflare; None se o token não puder lê-las."""
    global _remote
    if _remote and time.monotonic() - _remote[0] < REMOTE_SECONDS:
        return _remote[1]
    total: Optional[float] = None
    try:
        response = requests.post(GRAPHQL_URL, headers={"Authorization": f"Bearer {token}"}, timeout=5, json={
            "query": _ACCOUNT_QUERY, "variables": {"a": account, "d": f"{_today()}T00:00:00Z"}})
        data = response.json()
        if not data.get("errors"):
            groups = data["data"]["viewer"]["accounts"][0]["aiInferenceAdaptiveGroups"]
            total = sum(float(group["sum"]["totalNeurons"] or 0) for group in groups)
    except (requests.exceptions.RequestException, ValueError, KeyError, IndexError, TypeError):
        total = None
    _remote = (time.monotonic(), total)
    return total


def quota() -> Optional[Quota]:
    """Quanto da cota gratuita de hoje já foi usado; None sem a Cloudflare configurada."""
    keys = credentials()
    if not keys:
        return None
    usage = _load_usage()
    local = float(usage.get("neurons", 0))
    per_image = float(usage.get("last") or 0) or 173.0 * max(1, min(STEPS, 8)) / 4
    remote = account_usage(*keys)
    # As análises chegam com alguns minutos de atraso: o contador local cobre as imagens mais recentes
    if remote is not None and remote >= local:
        return Quota(remote, "conta", per_image)
    return Quota(local, "kepler", per_image)


def describe(quota: Quota) -> str:
    def number(value: float) -> str:
        return f"{value:,.0f}".replace(",", ".")

    text = (f"Cota de hoje na Cloudflare: {number(quota.used)} de {number(DAILY_NEURONS)} neurons ({quota.percent}%), "
            f"dá umas {quota.left} imagens até {reset_time()}.")
    if quota.source == "kepler":
        text += " Conta só o que o Kepler gerou."
    return text


def cloudflare(prompt: str, account: str, token: str) -> bytes:
    """Imagem JPEG do FLUX.1 schnell. Raises ProviderError."""
    import base64

    try:
        response = requests.post(CLOUDFLARE_URL.format(account=account), headers={"Authorization": f"Bearer {token}"},
                                 json={"prompt": prompt[:2048], "steps": max(1, min(STEPS, 8))}, timeout=(5, 90))
    except requests.exceptions.RequestException as exc:
        raise ProviderError(f"a Cloudflare não respondeu ({exc.__class__.__name__})") from None
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.status_code in (401, 403):
        raise ProviderError("a Cloudflare recusou o token", "auth")
    errors = " ".join(str(error.get("message", "")) for error in data.get("errors") or [] if isinstance(error, dict)).lower()
    if response.status_code == 429 or any(word in errors for word in ("neuron", "quota", "limit", "allocation")):
        mark_exhausted()
        raise ProviderError(f"a cota gratuita do dia na Cloudflare acabou (volta às {reset_time()})", "limit")
    if any(word in errors for word in ("nsfw", "safety", "flagged", "inappropriate")):
        raise ProviderError("a Cloudflare recusou esse pedido", "blocked")
    result = data.get("result") if isinstance(data.get("result"), dict) else data
    image = (result or {}).get("image")
    if not response.ok or not image:
        raise ProviderError(f"a Cloudflare respondeu com erro ({response.status_code})")
    usage = (result or {}).get("usage") or {}
    if isinstance(usage, dict) and isinstance(usage.get("neurons"), (int, float)):
        record(float(usage["neurons"]))
    return base64.b64decode(image)


def pollinations(prompt: str) -> bytes:
    """Imagem do Pollinations, sem chave. Raises ProviderError."""
    url = POLLINATIONS_URL.format(prompt=urllib.parse.quote(prompt[:900], safe=""))
    params = {"width": 1024, "height": 1024, "nologo": "true", "seed": random.randint(1, 2**31 - 1)}
    try:
        response = requests.get(url, params=params, timeout=(5, 120))
    except requests.exceptions.RequestException as exc:
        raise ProviderError(f"o Pollinations não respondeu ({exc.__class__.__name__})") from None
    if response.status_code in (402, 429):
        # Sem conta: uma imagem a cada 45 s por IP; a resposta diz quanto falta ("Retry after 20s")
        wait = re.search(r"retry after (\d+)", response.text, re.IGNORECASE)
        seconds = float(wait[1]) if wait else 45.0
        raise ProviderError(f"o Pollinations gratuito faz uma imagem a cada 45 segundos; tente de novo em {seconds:.0f} s",
                            "limit", seconds)
    if not response.ok or not response.headers.get("content-type", "").startswith("image/"):
        raise ProviderError(f"o Pollinations respondeu com erro ({response.status_code})")
    return response.content
