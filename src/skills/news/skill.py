"""
Skill de Notícias: manchetes do dia, por assunto ou tema, leitura do começo de uma matéria e abertura de sites.
"""

import subprocess
import time
from datetime import datetime, timezone
from typing import Any, List, Optional
from xml.etree import ElementTree

import requests

from skills.base import Skill
from skills.news import feed
from skills.news.feed import Headline
from skills.news.sites import SITES, TOPICS, find_site, find_topic

_PAGE = 5
# Por quanto tempo "abre a segunda" ainda se refere à última lista
_REMEMBER = 30 * 60


def _age(published: Optional[datetime]) -> str:
    if not published:
        return ""
    minutes = max(0, int((datetime.now(timezone.utc) - published).total_seconds() // 60))
    if minutes < 60:
        return f"há {minutes} minutos" if minutes > 1 else "agora"
    if minutes < 24 * 60:
        return "há 1 hora" if minutes < 120 else f"há {minutes // 60} horas"
    days = minutes // (24 * 60)
    return "há 1 dia" if days == 1 else f"há {days} dias"


class NewsSkill(Skill):
    """Manchetes e matérias de vários veículos, sem chave nem conta."""

    direct_actions = frozenset({"*"})

    def __init__(self) -> None:
        self._items: List[Headline] = []
        self._shown = 0
        self._heading = ""
        self._seen_at = 0.0
        # A última notícia lida ou aberta, para "abre essa notícia"
        self.last_index: Optional[int] = None

    @property
    def name(self) -> str:
        return "news"

    @property
    def description(self) -> str:
        return "Últimas notícias, por assunto ou tema; lê uma matéria da lista e abre sites de notícia."

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["headlines", "more", "read", "open"]},
                "topic": {"type": "string", "enum": list(TOPICS), "description": "Assunto geral das manchetes."},
                "query": {"type": "string", "description": "Tema específico, como 'Corinthians' ou 'inteligência artificial'."},
                "site": {"type": "string", "description": "Nome do site de notícias, como 'g1'."},
                "index": {"type": "integer", "description": "Número da notícia na última lista, para 'read' e 'open'."},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        action = str(kwargs.get("action") or "headlines").lower()
        topic, query, site = (str(kwargs.get(key) or "").strip() for key in ("topic", "query", "site"))
        index = kwargs.get("index")
        if action == "more":
            return self._more()
        if action == "read":
            return self._read(index)
        if action == "open":
            return self._open(index, site, topic)
        return self._headlines(topic, query, site)

    def recent(self) -> List[Headline]:
        """Notícias da última lista mostrada, enquanto ela ainda é assunto."""
        return self._items[: self._shown] if time.monotonic() - self._seen_at < _REMEMBER else []

    def forget(self) -> None:
        """Esquece a última lista, ao excluir a conversa."""
        self._items, self._shown, self.last_index = [], 0, None

    def _headlines(self, topic: str, query: str, site: str) -> str:
        key = find_topic(topic) or find_topic(query) or "geral"
        # O modelo às vezes manda como tema o que é um assunto da lista
        query = "" if find_topic(query) else query or ("" if find_topic(topic) else topic)
        known = find_site(site) if site else None
        if site and not known:
            query = f"{query} {site}".strip()
        domain = known[1].url.split("/")[2].removeprefix("www.") if known else ""
        try:
            items = feed.headlines(key, query, domain)
        except (requests.RequestException, ElementTree.ParseError, OSError):
            return "Erro: não consegui buscar as notícias agora. Confira a internet e tente de novo."
        about = f"sobre {query}" if query else f"do {known[1].label}" if known else TOPICS[key].label
        if not items:
            return f"Não encontrei notícias recentes {about}.".replace(" .", ".")
        self._items, self._shown, self.last_index, self._seen_at = items, 0, None, time.monotonic()
        self._heading = " ".join(f"Notícias {about}".split()) if about else "Principais notícias"
        return self._page(f"{self._heading} agora, {datetime.now().strftime('%H:%M')}:")

    def _more(self) -> str:
        if not self.recent():
            return self._headlines("", "", "")
        if self._shown >= len(self._items):
            return "Essas eram todas as notícias que encontrei."
        self._seen_at = time.monotonic()
        return self._page("Mais notícias:")

    def _page(self, heading: str) -> str:
        first = self._shown == 0
        page = self._items[self._shown : self._shown + _PAGE]
        lines = [
            f"{number}. {item.title} ({', '.join(filter(None, (item.source, _age(item.published))))})"
            for number, item in enumerate(page, self._shown + 1)
        ]
        self._shown += len(page)
        hint = "\n\nPosso contar mais sobre uma delas ou abrir no navegador." if first else ""
        return f"{heading}\n\n" + "\n".join(lines) + hint

    def _pick(self, index: Any) -> Optional[Headline]:
        items = self.recent()
        try:
            number = int(index)
        except (TypeError, ValueError):
            return items[0] if len(items) == 1 else None
        number = len(items) if number == -1 else number
        if not 1 <= number <= len(items):
            return None
        self.last_index = number
        return items[number - 1]

    def _read(self, index: Any) -> str:
        item = self._pick(index)
        if not item:
            return self._which()
        self._seen_at = time.monotonic()
        article = feed.read_article(item)
        if not article:
            return f"Não consegui ler o texto de \"{item.title}\", do veículo {item.source}. Posso abrir a matéria no navegador."
        origin = item.source if feed.same_site(article.domain, item.domain) else article.domain
        return f"**{item.title}**\n\n{article.text}\n\nFonte: {origin}"

    def _which(self) -> str:
        count = len(self.recent())
        return f"Qual delas? A última lista vai de 1 a {count}." if count else "Ainda não mostrei nenhuma notícia. Peça as últimas notícias primeiro."

    def _open(self, index: Any, site: str, topic: str) -> str:
        if index not in (None, ""):
            item = self._pick(index)
            if not item:
                return self._which()
            self._seen_at = time.monotonic()
            return self._launch(item.url, f"{item.title} ({item.source})")
        if site:
            known = find_site(site)
            if not known:
                return f"Erro: não conheço o site de notícias \"{site}\"."
            return self._launch(known[1].url, known[1].label)
        chosen = SITES[TOPICS[find_topic(topic) or "geral"].site]
        return self._launch(chosen.url, chosen.label)

    @staticmethod
    def _launch(url: str, label: str) -> str:
        # Só chegam aqui endereços da lista fixa de sites ou do próprio canal de notícias, sempre https
        try:
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            return f"Erro ao abrir o navegador: {exc}"
        return f"Abri no navegador: {label}."
