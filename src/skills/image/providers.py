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

from config.paths import BASE_DIR

CREDENTIALS_FILE = BASE_DIR / "cloudflare.json"
CLOUDFLARE_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/flux-1-schnell"
POLLINATIONS_URL = "https://image.pollinations.ai/prompt/{prompt}"
# Passos do FLUX.1 schnell: 4 é o padrão, 8 o máximo. Cada passo custa da cota diária.
STEPS = int(os.getenv("KEPLER_IMAGE_STEPS", "6"))


class ProviderError(RuntimeError):
    """Falha de um serviço. 'kind': auth (token recusado), limit (cota do dia), blocked (pedido recusado) ou other."""

    def __init__(self, message: str, kind: str = "other", retry: float = 0.0) -> None:
        super().__init__(message)
        self.kind = kind
        # Segundos até poder tentar de novo, quando o serviço diz
        self.retry = retry


def credentials() -> Optional[Tuple[str, str]]:
    """Conta e token da Cloudflare: do ambiente (CLOUDFLARE_ACCOUNT_ID e CLOUDFLARE_API_TOKEN) ou do arquivo salvo."""
    account, token = os.getenv("CLOUDFLARE_ACCOUNT_ID", ""), os.getenv("CLOUDFLARE_API_TOKEN", "")
    if account and token:
        return account, token
    try:
        data: Dict[str, str] = json.loads(CREDENTIALS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return (data["account"], data["token"]) if data.get("account") and data.get("token") else None


def verify(account: str, token: str) -> str:
    """Confere a conta e o token com uma chamada que não gasta a cota. Vazio se deu certo; senão, o motivo."""
    if not re.fullmatch(r"[0-9a-f]{32}", account):
        return "o ID da conta tem 32 letras e números (de 0 a 9 e de a até f); ele aparece na página do Workers AI"
    try:
        response = requests.get("https://api.cloudflare.com/client/v4/user/tokens/verify",
                                headers={"Authorization": f"Bearer {token}"}, timeout=10)
    except requests.exceptions.RequestException:
        return "não consegui falar com a Cloudflare para conferir o token"
    if not response.ok or not (response.json() if "json" in response.headers.get("content-type", "") else {}).get("success"):
        return "a Cloudflare não reconheceu esse token"
    return ""


def save_credentials(account: str, token: str) -> None:
    CREDENTIALS_FILE.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(CREDENTIALS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"account": account, "token": token}, handle)


def forget_credentials() -> bool:
    try:
        CREDENTIALS_FILE.unlink()
        return True
    except FileNotFoundError:
        return False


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
