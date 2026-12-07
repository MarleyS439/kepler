"""
Preparo do texto das respostas para a janela. Só usa a biblioteca padrão; o Pygments (que vem com o rich), se houver,
colore os blocos de código.
"""

import html
import re
from functools import lru_cache
from typing import List, NamedTuple, Tuple

import mathimage
from latex import readable_math
from links import find_links, link_for

_FENCE_RE = re.compile(r"^[ \t]*```[ \t]*([\w+#.-]*)[^\n`]*$")
_CODE_SPAN_RE = re.compile(r"(`+[^`\n]+`+)")
_BLOCK_RE = re.compile(r"\s*(?:\||#{1,6}\s|>|$)")
_MD_LINK_RE = re.compile(r"(\[[^\]\n]*\]\([^)\n]*\))")


class Segment(NamedTuple):
    """Trecho de uma resposta: texto ("text") ou código ("code")."""

    kind: str
    text: str
    language: str = ""


_KEPLER_IMAGE_RE = re.compile(r"!\[[^\]\n]{0,80}\]\(file:///[^()\s]*/Kepler/[\w.-]+\.(?:jpg|jpeg|png|webp)\)", re.IGNORECASE)


def split_segments(text: str) -> List[Segment]:
    """Separa os blocos de código do texto. Um bloco ainda sem fechamento (a resposta está chegando) já conta como código."""
    return split_tail(text)[0]


def split_tail(text: str) -> Tuple[List[Segment], int, int]:
    """
    Como split_segments, e também onde começa o último trecho, o único que ainda pode mudar enquanto a resposta chega:
    a posição no texto (a linha de abertura do bloco de código, ou a linha depois do fechamento) e quantos trechos
    vêm antes dele. Quem recebe a resposta aos pedaços só precisa separar de novo a partir dali.
    """
    segments: List[Segment] = []
    lines: List[str] = []
    kind, language = "text", ""
    boundary = before = position = 0

    def close() -> None:
        body = "\n".join(lines).strip("\n")
        if body.strip():
            segments.append(Segment(kind, body, language))
        lines.clear()

    for line in text.split("\n"):
        fence = _FENCE_RE.match(line)
        if fence and (kind == "text" or not fence[1]):
            close()
            opening = kind == "text"
            kind, language = ("code", fence[1]) if opening else ("text", "")
            # Um bloco aberto recomeça na própria cerca; o texto depois de um bloco, na linha seguinte. Uma cerca
            # ainda sem a quebra de linha pode mudar ("```" vira "````"), então ainda não serve de ponto de corte
            if position + len(line) < len(text):
                boundary, before = (position if opening else position + len(line) + 1), len(segments)
        else:
            lines.append(line)
        position += len(line) + 1
    close()
    return segments, boundary, before


def safe_markdown(text: str, math: bool = False) -> str:
    """
    Markdown para o Qt, sem HTML nem imagens: o texto pode vir de uma página ou de um arquivo, e carregar uma imagem
    remota bastaria para enviar dados para fora. As quebras de linha simples são mantidas.

    Com 'math', as fórmulas em LaTeX viram marcas que o HTML da mensagem troca pela fórmula desenhada (mathimage.py);
    sem, viram símbolos Unicode, para os campos que mostram o Markdown direto.
    """
    # A exceção: imagens geradas pelo Kepler, arquivos locais da pasta Kepler; a mensagem as mostra como miniatura
    kept = _KEPLER_IMAGE_RE.findall(text)
    text = _KEPLER_IMAGE_RE.sub("\x00", text)
    parts = _CODE_SPAN_RE.split(text)
    for index, part in enumerate(parts):
        # Fora do código, fórmulas em LaTeX viram imagens (math) ou símbolos: o Qt não desenha LaTeX
        parts[index] = _linked(mathimage.mark(part) if math else readable_math(part)) if index % 2 == 0 else _linked_code(part)
    joined = "".join(parts)
    for image in kept:
        joined = joined.replace("\x00", image, 1)
    lines = joined.split("\n")
    result = []
    for line, following in zip(lines, [*lines[1:], ""]):
        plain = _BLOCK_RE.match(line) or _BLOCK_RE.match(following)
        result.append(line if plain else line.rstrip() + "  ")
    return "\n".join(result)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace("![", "[")


def _linked(text: str) -> str:
    """Texto comum escapado, com URLs e caminhos soltos virando links. Links que já vêm em Markdown ficam como estão."""
    pieces = _MD_LINK_RE.split(text.replace("![", "["))
    for index, piece in enumerate(pieces):
        if index % 2:
            pieces[index] = _escape(piece)
            continue
        out, position = [], 0
        for link in find_links(piece):
            label = re.sub(r"([\\`*_\[\]])", r"\\\1", link.text)
            out += [_escape(piece[position:link.start]), f"[{_escape(label)}]({link.url.replace('&', '&amp;')})"]
            position = link.end
        pieces[index] = "".join(out) + _escape(piece[position:])
    return "".join(pieces)


def _linked_code(span: str) -> str:
    """Um caminho ou URL entre crases (pode ter espaços) vira link, ainda com a fonte de código."""
    url = link_for(span.strip("`"))
    return f"[{span}]({url.replace('&', '&amp;')})" if url else span


def safe_document(text: str) -> str:
    """Uma resposta inteira, com os blocos de código, em Markdown seguro para um único campo de texto."""
    return "\n\n".join(
        safe_markdown(segment.text) if segment.kind == "text" else f"````\n{segment.text}\n````" for segment in split_segments(text)
    )


_PLAIN_RULES = (
    (re.compile(r"```.*?(?:```|\Z)", re.DOTALL), " [código] "),
    # Títulos, citações, marcadores de lista e linhas de tabela
    (re.compile(r"^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?|[-*+][ \t]+(?:\[[ xX]\][ \t]+)?)", re.MULTILINE), ""),
    (re.compile(r"^[ \t]*\|?[ \t]*:?-{3,}.*$", re.MULTILINE), ""),
    (re.compile(r"!?\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"(\*\*|__|~~)(.+?)\1"), r"\2"),
    (re.compile(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])"), r"\1"),
    (re.compile(r"[ \t]*\|[ \t]*"), " "),
)


def plain_text(text: str) -> str:
    """A resposta sem a marcação do Markdown, numa linha só."""
    text = readable_math(text)
    for pattern, replacement in _PLAIN_RULES:
        text = pattern.sub(replacement, text)
    return " ".join(text.replace("`", "").split())


def excerpt(text: str, limit: int = 220) -> str:
    """Começo da resposta em texto simples, para notificações."""
    text = plain_text(text)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


# Estilos do Pygments para fundo claro e escuro; o fundo continua o do tema da janela
_STYLES = {False: ("default", "friendly"), True: ("github-dark", "monokai")}
# Blocos maiores que isso ficam sem cor: colorir a cada fragmento recebido pesaria
_HIGHLIGHT_LIMIT = 60_000


@lru_cache(maxsize=64)
def highlight_code(code: str, language: str = "", dark: bool = False, wrap: bool = False) -> str:
    """
    O bloco de código em HTML com as cores da linguagem, para um TextEdit em RichText. Sem linguagem conhecida, sem o
    Pygments ou num bloco grande demais, só o texto escapado. O espaçamento é preservado; com 'wrap', as linhas longas
    quebram.
    """
    colored = _pygments(code, language, dark) if len(code) <= _HIGHLIGHT_LIMIT else None
    body = colored if colored is not None else html.escape(code)
    # Uma quebra no fim viraria uma linha vazia a mais no bloco
    return f'<div style="white-space: {"pre-wrap" if wrap else "pre"};">{body.rstrip(chr(10))}</div>'


def _pygments(code: str, language: str, dark: bool):
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import get_lexer_by_name
        from pygments.styles import get_style_by_name
        from pygments.util import ClassNotFound
    except ImportError:
        return None
    name = {"sh": "bash", "shell": "bash", "zsh": "bash", "py": "python", "js": "javascript", "ts": "typescript",
            "yml": "yaml", "c++": "cpp", "qml": "qml"}.get(language.lower(), language.lower())
    if not name or name in ("text", "txt", "plain", "plaintext", "output", "console-output"):
        return None
    try:
        lexer = get_lexer_by_name(name, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None
    for style_name in _STYLES[dark]:
        try:
            style = get_style_by_name(style_name)
            break
        except ClassNotFound:
            continue
    else:
        return None
    formatter = HtmlFormatter(style=style, noclasses=True, nowrap=True)
    colored = highlight(code, lexer, formatter)
    # O Qt não entende o "line-height" e o fundo de cada trecho briga com o do tema
    return re.sub(r"background-color: ?#[0-9a-fA-F]{3,8};? ?", "", colored)
