"""
Endereços e caminhos clicáveis nas respostas: https://…, ~/Downloads/doc.pdf, /home/…/pasta.

Só usa a biblioteca padrão: serve à janela (Python do sistema) e ao terminal (ambiente do assistente).
Daqui só sai o endereço; quem abre decide o que é seguro abrir (desktop/app.py, openLink).
"""

import os
import re
from typing import Iterator, NamedTuple, Optional
from urllib.parse import quote

# Um caminho começa no início da pasta pessoal ou numa pasta conhecida do sistema; sem espaços (com espaços, só entre
# crases, ver link_for). Pontuação no fim ("veja ~/a.pdf.") fica de fora.
_PATH = r"(?:~|/(?:home|tmp|mnt|media|run/media|opt|srv|usr|etc|var))(?:/[^\s<>()\[\]{}\"'`*|,;]+)+/?"
_URL = r"https?://[^\s<>()\[\]{}\"'`*|]+"
LINK_RE = re.compile(rf"(?<![\w/~.:-])(?:{_URL}|{_PATH})")
_TRAILING = ".,:;!?…"


class Link(NamedTuple):
    start: int
    end: int
    text: str
    url: str


def link_for(text: str) -> Optional[str]:
    """O endereço de um texto que é inteiro uma URL ou um caminho (pode ter espaços), ou None."""
    text = text.strip()
    if re.fullmatch(_URL, text):
        return text
    if re.fullmatch(r"(?:~|/(?:home|tmp|mnt|media|run/media|opt|srv|usr|etc|var))(?:/[^\n<>\"`*|]+)+/?", text):
        return "file://" + quote(os.path.expanduser(text))
    return None


def find_links(text: str) -> Iterator[Link]:
    """As URLs e os caminhos soltos num texto, sem a pontuação final."""
    for match in LINK_RE.finditer(text):
        found = match[0].rstrip(_TRAILING)
        if len(found) < 3 or found in ("~/", "/home/"):
            continue
        url = link_for(found)
        if url:
            yield Link(match.start(), match.start() + len(found), found, url)
