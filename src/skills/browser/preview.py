"""
Preview de links para a janela: baixa só o cabeçalho de uma página e devolve título, descrição e favicon.

Nada da página é executado: apenas o HTML é lido e analisado. Toda requisição passa pela mesma verificação de
destino das outras buscas (is_safe_url + proxy seguro), que recusa endereços locais/privados e confere cada
redirecionamento. O favicon é trazido pelo mesmo caminho e devolvido embutido (data URI), para a interface nunca
buscar uma imagem direto de um host arbitrário.
"""

import base64
import urllib.parse
from typing import Dict, Optional

import requests
from bs4 import BeautifulSoup

from skills.guardrails import is_safe_url
from skills.safe_proxy import proxy_url

_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"}
_MAX_HTML = 500_000
_MAX_ICON = 100_000


def _meta(soup: BeautifulSoup, *, prop: str = "", name: str = "") -> str:
    """Conteúdo de uma <meta property=...> (Open Graph) ou <meta name=...>."""
    tag = None
    if prop:
        tag = soup.find("meta", attrs={"property": prop})
    if not tag and name:
        tag = soup.find("meta", attrs={"name": name})
    content = tag.get("content") if tag else ""
    return content.strip() if isinstance(content, str) else ""


def _favicon(soup: BeautifulSoup, base_url: str) -> str:
    """Acha o ícone da página, baixa pelo proxy seguro e devolve como data URI (ou vazio)."""
    href = ""
    for rel in ("icon", "shortcut icon", "apple-touch-icon"):
        link = soup.find("link", rel=lambda value, r=rel: bool(value) and r in " ".join(value).lower())
        if link and isinstance(link.get("href"), str):
            href = link["href"].strip()
            break
    candidate = urllib.parse.urljoin(base_url, href) if href else urllib.parse.urljoin(base_url, "/favicon.ico")
    ok, validated = is_safe_url(candidate, allow_local=False)
    if not ok:
        return ""
    try:
        proxy = proxy_url()
        r = requests.get(validated, headers=_HEADERS, timeout=3, stream=True, proxies={"http": proxy, "https": proxy})
        ctype = r.headers.get("content-type", "")
        if r.status_code != 200 or not ctype.startswith("image/"):
            return ""
        raw = r.raw.read(_MAX_ICON + 1, decode_content=True)
    except (requests.RequestException, OSError, ValueError):
        return ""
    if not raw or len(raw) > _MAX_ICON:
        return ""
    mime = ctype.split(";")[0].strip()
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def fetch_preview(url: str) -> Optional[Dict[str, str]]:
    """
    Título, descrição e favicon de um site, para o cartão de preview ao passar o mouse sobre um link.

    Devolve None quando o endereço não é seguro, a página não responde, não é HTML ou não tem nem título nem
    descrição. O dicionário traz sempre as chaves url, title, description e favicon (favicon pode vir vazio).
    """
    if not url.startswith(("http://", "https://")):
        return None
    ok, validated = is_safe_url(url, allow_local=False)
    if not ok:
        return None
    try:
        proxy = proxy_url()
        r = requests.get(validated, headers=_HEADERS, timeout=4, stream=True, proxies={"http": proxy, "https": proxy})
        ctype = r.headers.get("content-type", "")
        if r.status_code != 200 or "html" not in ctype:
            return None
        raw = r.raw.read(_MAX_HTML, decode_content=True)
    except (requests.RequestException, OSError, ValueError):
        return None

    soup = BeautifulSoup(raw, "html.parser")
    title = _meta(soup, prop="og:title") or (soup.title.get_text(strip=True) if soup.title else "")
    description = _meta(soup, prop="og:description") or _meta(soup, name="description")
    if not title and not description:
        return None
    # A URL final (depois dos redirecionamentos, cada um conferido pelo proxy) ancora o favicon
    final_url = getattr(r, "url", "") or validated
    return {
        "url": url,
        "title": " ".join(title.split())[:200],
        "description": " ".join(description.split())[:400],
        "favicon": _favicon(soup, final_url),
    }
