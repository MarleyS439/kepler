"""
Assuntos e sites de notícia que o assistente conhece pelo nome.
"""

import re
from typing import Dict, NamedTuple, Optional, Tuple

from actions.intent_router import fold


class Topic(NamedTuple):
    """Assunto: como é chamado, a seção do Google Notícias, o canal reserva e o site aberto por padrão."""

    pattern: str
    label: str
    section: str
    backup: str
    site: str


class Site(NamedTuple):
    """Site de notícia: como as pessoas o chamam, o nome na resposta e o endereço."""

    pattern: str
    label: str
    url: str


_G1 = "https://g1.globo.com/rss/g1/"

TOPICS: Dict[str, Topic] = {
    "geral": Topic(r"gera(?:l|is)|dia|todos os assuntos", "", "", _G1, "g1"),
    "brasil": Topic(r"brasil|nacional|nacionais|pais|brasileiras?", "do Brasil", "NATION", f"{_G1}brasil/", "g1"),
    "mundo": Topic(r"mundo|internaciona(?:l|is)|exterior|mundiais", "do mundo", "WORLD", f"{_G1}mundo/", "bbc"),
    "economia": Topic(r"economia|economicas?|negocios|mercado(?: financeiro)?|financas", "de economia", "BUSINESS", f"{_G1}economia/", "infomoney"),
    "tecnologia": Topic(r"tecnologia|tecnologicas?|tech|informatica", "de tecnologia", "TECHNOLOGY", f"{_G1}tecnologia/", "tecnoblog"),
    "esportes": Topic(r"esportes?|esportivas?", "de esportes", "SPORTS", "https://ge.globo.com/rss/ge/", "ge"),
    "entretenimento": Topic(r"entretenimento|famosos|celebridades|cultura", "de entretenimento", "ENTERTAINMENT", f"{_G1}pop-arte/", "g1"),
    "ciencia": Topic(r"ciencias?|cientificas?", "de ciência", "SCIENCE", f"{_G1}ciencia/", "g1"),
    "saude": Topic(r"saude", "de saúde", "HEALTH", f"{_G1}saude/", "g1"),
}

SITES: Dict[str, Site] = {
    "g1": Site(r"g ?1|g um|ge um", "G1", "https://g1.globo.com"),
    "globo": Site(r"globo(?:\.com)?|globo ponto com", "Globo.com", "https://www.globo.com"),
    "oglobo": Site(r"jornal o globo|o globo", "O Globo", "https://oglobo.globo.com"),
    "ge": Site(r"ge|globo ?esporte", "ge", "https://ge.globo.com"),
    "uol": Site(r"uol", "UOL", "https://www.uol.com.br"),
    "folha": Site(r"folha(?: de (?:sao paulo|s\.? ?paulo))?", "Folha de S.Paulo", "https://www.folha.uol.com.br"),
    "estadao": Site(r"estadao|estado de sao paulo", "Estadão", "https://www.estadao.com.br"),
    "cnn": Site(r"cnn(?: brasil)?", "CNN Brasil", "https://www.cnnbrasil.com.br"),
    "bbc": Site(r"bbc(?: (?:news )?brasil)?", "BBC News Brasil", "https://www.bbc.com/portuguese"),
    "agenciabrasil": Site(r"agencia brasil", "Agência Brasil", "https://agenciabrasil.ebc.com.br"),
    "r7": Site(r"r ?7|r sete", "R7", "https://www.r7.com"),
    "terra": Site(r"(?:portal )?terra", "Terra", "https://www.terra.com.br"),
    "metropoles": Site(r"metropoles", "Metrópoles", "https://www.metropoles.com"),
    "poder360": Site(r"poder ?(?:360|trezentos e sessenta)", "Poder360", "https://www.poder360.com.br"),
    "veja": Site(r"revista veja|veja", "Veja", "https://veja.abril.com.br"),
    "exame": Site(r"revista exame|exame", "Exame", "https://exame.com"),
    "valor": Site(r"valor economico", "Valor Econômico", "https://valor.globo.com"),
    "infomoney": Site(r"info ?money", "InfoMoney", "https://www.infomoney.com.br"),
    "tecnoblog": Site(r"tecnoblog", "Tecnoblog", "https://tecnoblog.net"),
    "tecmundo": Site(r"tec ?mundo", "TecMundo", "https://www.tecmundo.com.br"),
    "canaltech": Site(r"canal ?tech", "Canaltech", "https://canaltech.com.br"),
    "olhardigital": Site(r"olhar digital", "Olhar Digital", "https://olhardigital.com.br"),
    "espn": Site(r"espn", "ESPN Brasil", "https://www.espn.com.br"),
    "lance": Site(r"lance!?", "Lance!", "https://www.lance.com.br"),
    "googlenews": Site(r"google (?:noticias|news)", "Google Notícias", "https://news.google.com/?hl=pt-BR&gl=BR&ceid=BR:pt-419"),
}

# Nomes que também são palavras comuns ou programas: só valem com "site", "portal" ou "notícias" ao lado
AMBIGUOUS = frozenset({"terra", "veja", "exame", "lance", "ge", "folha"})


def find_topic(text: str) -> Optional[str]:
    """Assunto citado, ou None se for um tema livre."""
    wanted = fold(text).strip()
    return next((key for key, topic in TOPICS.items() if key == wanted or re.fullmatch(topic.pattern, wanted)), None)


def find_site(text: str) -> Optional[Tuple[str, Site]]:
    """Site citado pelo nome, ou None."""
    wanted = re.sub(r"^(?:(?:o|a) )?(?=(?:site|portal|jornal|revista) )(?:site|portal) (?:d[aeo] )?", "", fold(text).strip())
    for candidate in (wanted, re.sub(r"^(?:o|a) ", "", wanted)):
        for key, site in SITES.items():
            if key == candidate or re.fullmatch(site.pattern, candidate):
                return key, site
    return None
