"""
Markdown das respostas em HTML para o TextEdit do Qt, com o visual da janela: código no meio do texto com fundo,
tabelas com bordas, citações destacadas e títulos no tamanho de uma conversa.

O próprio Qt converte (QTextDocument entende Markdown); aqui só se ajusta o HTML que ele gera, que vem com a fonte e
as cores fixas dele. Nenhuma imagem do texto passa (ele pode vir de uma página ou de um arquivo); só as fórmulas em
LaTeX, desenhadas pelo próprio Kepler num arquivo local (mathimage.py).
"""

import re
from functools import lru_cache

from PySide6.QtGui import QTextDocument

import mathimage

_BODY_RE = re.compile(r"<body[^>]*>")
_IMAGE_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_LINK_COLOR_RE = re.compile(r"(<a [^>]*>)<span style=\" color:#[0-9a-fA-F]{6};\">(.*?)</span>", re.DOTALL)
_MONO_RE = re.compile(r"<span style=\" font-family:'monospace';")
_TABLE_RE = re.compile(r"<table border=\"1\" style=\" border-collapse:collapse;\" cellpadding=\"4\">(.*?)</table>", re.DOTALL)
_FIRST_ROW_RE = re.compile(r"<tr>(.*?)</tr>", re.DOTALL)
# Parágrafos de uma citação: o Qt os recua dos dois lados; os seguidos formam uma citação só
_QUOTE_RE = re.compile(r"(?:<p style=\"[^\"]*margin-left:40px; margin-right:40px;[^\"]*\">.*?</p>\s*)+", re.DOTALL)
_HEADING_SIZES = {"xx-large": "x-large", "x-large": "large", "large": "medium"}


@lru_cache(maxsize=256)
def markdown_html(text: str, link: str, line: str, shade: str, mono: str, ink: str = "") -> str:
    """
    O Markdown em HTML.

    Args:
        link: Cor dos links.
        line: Cor das bordas das tabelas.
        shade: Fundo do código no meio do texto, do cabeçalho das tabelas e das citações.
        mono: Família da fonte de largura fixa.
        ink: Cor do texto, para desenhar as fórmulas em LaTeX (sem ela, as fórmulas ficam em símbolos).
    """
    document = QTextDocument()
    document.setMarkdown(text)
    html = document.toHtml()
    # A fonte e o tamanho são os do campo de texto, não os padrões do Qt
    html = _BODY_RE.sub("<body>", html, count=1)
    html = _IMAGE_RE.sub("", html)
    html = _LINK_COLOR_RE.sub(lambda m: f'{m[1]}<span style=" color:{link};">{m[2]}</span>', html)
    html = _MONO_RE.sub(f"<span style=\" font-family:'{mono}'; background-color:{shade};", html)
    html = re.sub(r"font-size:(xx-large|x-large|large);", lambda m: f"font-size:{_HEADING_SIZES[m[1]]};", html)
    html = _TABLE_RE.sub(lambda m: _table(m[1], line, shade), html)
    html = _QUOTE_RE.sub(lambda m: _quote(m[0], shade), html)
    # Depois de tirar as imagens do texto: as fórmulas são as únicas que entram, desenhadas pelo Kepler
    html = mathimage.to_html(html, ink) if ink else mathimage.strip(html)
    return html


def _table(rows: str, line: str, shade: str) -> str:
    # O cabeçalho (primeira linha) em negrito, com fundo
    head = _FIRST_ROW_RE.search(rows)
    if head:
        cells = head[1].replace("<td>", f'<td bgcolor="{shade}" style=" font-weight:700;">')
        rows = rows[:head.start()] + f"<tr>{cells}</tr>" + rows[head.end():]
    return (f'<table border="1" cellspacing="0" cellpadding="6" style=" border-collapse:collapse; border-color:{line};'
            f' border-style:solid; margin-top:6px; margin-bottom:6px;">{rows}</table>')


def _quote(paragraphs: str, shade: str) -> str:
    inner = re.sub(r"margin-left:40px; margin-right:40px;", "margin-left:0px; margin-right:0px;", paragraphs)
    return (f'<table width="100%" cellspacing="0" cellpadding="8" style=" margin-top:6px; margin-bottom:6px;">'
            f'<tr><td bgcolor="{shade}">{inner}</td></tr></table>')
