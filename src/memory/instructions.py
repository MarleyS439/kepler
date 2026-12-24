"""
Instruções personalizadas da pessoa para o jeito de responder, como "explique com mais detalhes".

Entram no system prompt de todas as conversas, depois das regras fixas e das preferências. Valem para estilo,
profundidade e formato; as regras de ferramentas, segurança e privacidade continuam valendo. Ficam em
settings.json (~/.voice_assistant), no próprio computador, e só a pessoa as escreve.
"""

import re

from core import settings

MAX_CHARS = 4000


def _clean(text: str) -> str:
    """Mantém quebras de linha úteis, tira controles e espaços sobrando nas pontas."""
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch in "\n\t" or ch.isprintable())
    lines = [line.rstrip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def load() -> str:
    """Instruções salvas; vazio quando a pessoa ainda não escreveu nenhuma."""
    saved = settings.load().get("instructions")
    return _clean(saved) if isinstance(saved, str) else ""


def save(text: str) -> str:
    """Grava as instruções limpas; levanta ValueError se passarem do limite."""
    cleaned = _clean(text)
    if len(cleaned) > MAX_CHARS:
        raise ValueError(f"As instruções têm {len(cleaned)} caracteres; o máximo é {MAX_CHARS}.")
    settings.save(instructions=cleaned)
    return cleaned


def clear() -> None:
    """Volta ao prompt padrão."""
    settings.save(instructions="")
