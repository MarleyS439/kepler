"""
Preparo do texto das respostas para a janela. Só usa a biblioteca padrão.
"""

import re
from typing import List, NamedTuple

_FENCE_RE = re.compile(r"^[ \t]*```[ \t]*([\w+#.-]*)[^\n`]*$")
_CODE_SPAN_RE = re.compile(r"(`+[^`\n]+`+)")
_BLOCK_RE = re.compile(r"\s*(?:\||#{1,6}\s|>|$)")


class Segment(NamedTuple):
    """Trecho de uma resposta: texto ("text") ou código ("code")."""

    kind: str
    text: str
    language: str = ""


def split_segments(text: str) -> List[Segment]:
    """Separa os blocos de código do texto. Um bloco ainda sem fechamento (a resposta está chegando) já conta como código."""
    segments: List[Segment] = []
    lines: List[str] = []
    kind, language = "text", ""

    def close() -> None:
        body = "\n".join(lines).strip("\n")
        if body.strip():
            segments.append(Segment(kind, body, language))
        lines.clear()

    for line in text.split("\n"):
        fence = _FENCE_RE.match(line)
        if fence and (kind == "text" or not fence[1]):
            close()
            kind, language = ("code", fence[1]) if kind == "text" else ("text", "")
        else:
            lines.append(line)
    close()
    return segments


def safe_markdown(text: str) -> str:
    """
    Markdown para o Qt, sem HTML nem imagens: o texto pode vir de uma página ou de um arquivo, e carregar uma imagem
    remota bastaria para enviar dados para fora. As quebras de linha simples são mantidas.
    """
    parts = _CODE_SPAN_RE.split(text)
    for index in range(0, len(parts), 2):
        parts[index] = parts[index].replace("&", "&amp;").replace("<", "&lt;").replace("![", "[")
    lines = "".join(parts).split("\n")
    result = []
    for line, following in zip(lines, [*lines[1:], ""]):
        plain = _BLOCK_RE.match(line) or _BLOCK_RE.match(following)
        result.append(line if plain else line.rstrip() + "  ")
    return "\n".join(result)


def safe_document(text: str) -> str:
    """Uma resposta inteira, com os blocos de código, em Markdown seguro para um único campo de texto."""
    return "\n\n".join(
        safe_markdown(segment.text) if segment.kind == "text" else f"````\n{segment.text}\n````" for segment in split_segments(text)
    )


def excerpt(text: str, limit: int = 220) -> str:
    """Começo da resposta em texto simples, para notificações."""
    text = " ".join(re.sub(r"```.*?(?:```|\Z)", " [código] ", text, flags=re.DOTALL).replace("**", "").replace("`", "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"
