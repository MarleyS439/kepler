"""
Onde as imagens são geradas, sempre de graça.

- Cloudflare Workers AI (FLUX.1 schnell): a melhor qualidade, 1024×1024, em poucos segundos. Precisa de uma
  conta gratuita e de um token; o plano gratuito dá 10.000 "neurons" por dia e, passando disso, só falha até o
  dia seguinte, sem cobrar.
- Pollinations: sem conta nem chave. Sem cadastro entrega até 768×768, com a marca do serviço num canto e
  qualidade menor. Fica como reserva.
"""

import json
import os
import re
import random
import urllib.parse
from typing import Dict, Optional, Tuple

import requests

from core import wallet

# Conta e token ficam no KWallet (pasta "Kepler"), nunca em arquivo
WALLET_KEY = "cloudflare"
_cached: Optional[Tuple[str, str]] = None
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
    global _cached
    wallet.write(WALLET_KEY, json.dumps({"account": account, "token": token}))
    _cached = (account, token)


def forget_credentials() -> bool:
    global _cached
    _cached = None
    return wallet.remove(WALLET_KEY)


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
        raise ProviderError("a cota gratuita do dia na Cloudflare acabou", "limit")
    if any(word in errors for word in ("nsfw", "safety", "flagged", "inappropriate")):
        raise ProviderError("a Cloudflare recusou esse pedido", "blocked")
    result = data.get("result") if isinstance(data.get("result"), dict) else data
    image = (result or {}).get("image")
    if not response.ok or not image:
        raise ProviderError(f"a Cloudflare respondeu com erro ({response.status_code})")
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
