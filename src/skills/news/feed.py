"""
Leitura das manchetes e do começo das matérias. Não usa chave nem conta.

As manchetes vêm do RSS do Google Notícias, que já as ordena por importância e reúne vários veículos.
Se ele falhar, valem os canais do G1.
"""

import html
import logging
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List, NamedTuple, Optional, Set
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

from actions.intent_router import fold
from skills.news.sites import TOPICS
from skills.safe_proxy import proxy_url

_GOOGLE = "https://news.google.com/rss"
_LOCALE = {"hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419"}
_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"}
_MAX_BYTES = 3_000_000
_BOILERPLATE = re.compile(
    r"^(?:leia|veja|assista|siga|assine|clique|receba|compartilh|foto|imagem|credito|publicidade|newsletter|inscreva|entre no|participe|\W*(?:📱|✅|▶))|"
    r"\b(?:cookies|whatsapp|todos os direitos|javascript|assinante)\b"
)

# Páginas com um caractere inválido geram avisos que apareceriam no terminal
logging.getLogger("bs4.dammit").setLevel(logging.ERROR)


class Headline(NamedTuple):
    """Manchete, com o veículo, o site dele, o endereço e a hora da publicação."""

    title: str
    source: str
    domain: str
    url: str
    published: Optional[datetime]


class Article(NamedTuple):
    """Começo de uma matéria e o site de onde foi lido."""

    text: str
    domain: str


def _clean(text: Optional[str]) -> str:
    """Texto de uma linha só, sem marcações nem caracteres invisíveis: vem de fora e vai para a tela e a voz."""
    plain = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    plain = re.sub(r"[*_`\[\]<>#|\\]", "", plain)
    line = " ".join("".join(c if c.isprintable() else " " for c in plain).split())
    # Links no meio da frase deixam espaços antes da pontuação
    return re.sub(r"(\() | (?=[,.;:!?)](?:\s|$|[,.;)]))", r"\1", line)


def _domain(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.").removeprefix("www1.")


def _words(text: str) -> Set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", fold(text)))


def similarity(first: str, second: str) -> float:
    """Quanto duas manchetes têm em comum, de 0 a 1, pela menor delas."""
    a, b = _words(first), _words(second)
    return len(a & b) / min(len(a), len(b)) if min(len(a), len(b)) >= 3 else 0.0


def _read(url: str, params: Optional[Dict[str, str]] = None) -> List[Headline]:
    with requests.get(url, params=params, headers=_HEADERS, timeout=(4, 8), stream=True) as response:
        response.raise_for_status()
        root = ElementTree.fromstring(response.raw.read(_MAX_BYTES, decode_content=True))
    found = []
    for item in root.iter("item"):
        title, link = _clean(item.findtext("title")), (item.findtext("link") or "").strip()
        origin = item.find("source")
        source = _clean(origin.text) if origin is not None else {"ge.globo.com": "ge"}.get(_domain(link), "G1")
        domain = _domain(origin.get("url", "")) if origin is not None else _domain(link)
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "")
            published = published if published.tzinfo else published.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            published = None
        title = title.removesuffix(f" - {source}").strip()
        if title and link.startswith("https://"):
            found.append(Headline(title[:220], source[:60], domain, link, published))
    return found


def _arrange(items: List[Headline]) -> List[Headline]:
    """Tira as repetidas e passa as das últimas 24 horas para a frente, sem mudar a ordem de importância."""
    unique: List[Headline] = []
    for item in items[:60]:
        if not any(similarity(item.title, other.title) >= 0.6 for other in unique):
            unique.append(item)
    limit = datetime.now(timezone.utc) - timedelta(hours=24)
    return sorted(unique, key=lambda h: not (h.published and h.published >= limit))


def headlines(topic: str = "geral", query: str = "", domain: str = "") -> List[Headline]:
    """
    Busca manchetes por assunto, tema livre ou site.

    Raises:
        requests.RequestException: Sem conexão, ou serviço fora do ar.
    """
    if query or domain:
        terms = " ".join(filter(None, (query, f"site:{domain}" if domain else "", "when:7d" if query else "when:1d")))
        return _arrange(_read(f"{_GOOGLE}/search", {"q": terms, **_LOCALE}))
    info = TOPICS[topic]
    try:
        found = _read(f"{_GOOGLE}/headlines/section/topic/{info.section}" if info.section else _GOOGLE, _LOCALE)
    except (requests.RequestException, ElementTree.ParseError, OSError):
        found = []
    return _arrange(found or _read(info.backup))


class _Page(NamedTuple):
    """Página que pode ser a da matéria."""

    title: str
    url: str
    summary: str = ""


def _bing(title: str) -> List[_Page]:
    """O RSS do Bing traz o endereço original e um resumo."""
    try:
        params = {"q": title, "format": "rss", "setlang": "pt-BR", "cc": "BR"}
        with requests.get("https://www.bing.com/news/search", params=params, headers=_HEADERS, timeout=(4, 6), stream=True) as response:
            response.raise_for_status()
            root = ElementTree.fromstring(response.raw.read(_MAX_BYTES, decode_content=True))
    except (requests.RequestException, ElementTree.ParseError, OSError):
        return []
    pages = []
    for item in root.iter("item"):
        link = item.findtext("link") or ""
        url = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get("url", [link])[0]
        pages.append(_Page(_clean(item.findtext("title")), url, _clean(item.findtext("description"))))
    return pages


def _ddgs(title: str) -> List[_Page]:
    from ddgs import DDGS

    def search(kind: str) -> List[_Page]:
        try:
            found = getattr(DDGS(timeout=6), kind)(title, region="br-pt", max_results=8)
        except Exception:  # A biblioteca usa exceções próprias, inclusive para "nenhum resultado"
            return []
        return [_Page(r.get("title", ""), r.get("href") or r.get("url") or "") for r in found]

    with ThreadPoolExecutor(2) as pool:
        return [page for batch in pool.map(search, ("news", "text")) for page in batch]


def _match(page: _Page, title: str) -> float:
    """Semelhança com a manchete pelo título ou pelo fim do endereço, que costuma repeti-lo."""
    slug = urllib.parse.urlsplit(page.url).path.rstrip("/").rsplit("/", 1)[-1]
    return max(similarity(page.title, title), similarity(slug, title))


def _opening(url: str, max_chars: int = 650) -> str:
    """Primeiros parágrafos da página, ou vazio."""
    try:
        # O proxy confere o destino de cada redirecionamento
        proxy = proxy_url()
        with requests.get(url, headers=_HEADERS, timeout=(4, 6), stream=True, proxies={"http": proxy, "https": proxy}) as response:
            if response.status_code != 200 or "html" not in response.headers.get("content-type", ""):
                return ""
            soup = BeautifulSoup(response.raw.read(_MAX_BYTES, decode_content=True), "html.parser")
    except (requests.RequestException, OSError, ValueError):
        return ""
    meta = soup.find("meta", property="og:description") or soup.find("meta", attrs={"name": "description"})
    parts = [_clean(str(meta.get("content") or ""))] if meta else []
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "figure"]):
        tag.decompose()
    parts += [_clean(p.get_text(" ", strip=True)) for p in (soup.find("article") or soup).find_all("p")]

    # O resumo cortado no meio só repete o primeiro parágrafo
    if len(parts) > 1 and parts[0].endswith(("...", "…")):
        parts = [*parts[1:], parts[0]]

    chosen: List[str] = []
    for text in parts:
        if len(text) < 60 or _BOILERPLATE.search(fold(text)) or any(similarity(text, other) >= 0.75 for other in chosen):
            continue
        if chosen and sum(map(len, chosen)) + len(text) > max_chars:
            break
        chosen.append(text if len(text) <= max_chars else text[:max_chars].rsplit(" ", 1)[0] + "…")
    return "\n\n".join(chosen)


def read_article(item: Headline) -> Optional[Article]:
    """
    Lê o começo da matéria. O link do Google só abre num navegador, então a página é procurada pelo título,
    e só vale se o título for mesmo o dela. O veículo original tem preferência.
    """
    if _domain(item.url) != "news.google.com":
        text = _opening(item.url)
        return Article(text, _domain(item.url)) if text else None
    for search in (_bing, _ddgs):
        same = [page for page in search(item.title) if page.url.startswith("https://") and _match(page, item.title) >= 0.65]
        same.sort(key=lambda page: (not same_site(_domain(page.url), item.domain), -_match(page, item.title)))
        for page in same[:2]:
            text = _opening(page.url) or (page.summary if len(page.summary) >= 60 else "")
            if text:
                return Article(text, _domain(page.url))
    return None


def same_site(found: str, expected: str) -> bool:
    """Indica se o endereço encontrado é do veículo da manchete."""
    return found == expected or found.endswith(f".{expected}")
