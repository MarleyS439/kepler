"""
Idioma do sistema para as descrições dos comandos internos.

Os nomes dos comandos são sempre em inglês; o que explica cada um (ajuda, uso e grupos) segue o locale
do computador. São suportados português e inglês; outros locales usam inglês.
"""

import locale as _locale
import os
from typing import Any, Mapping, Optional

SUPPORTED = ("pt", "en")
FALLBACK = "en"


def _language_of(tag: str) -> str:
    """Código principal de um locale ('pt_BR.UTF-8' -> 'pt'); vazio para C/POSIX."""
    tag = (tag or "").strip()
    if not tag or tag.upper() in ("C", "POSIX") or tag.upper().startswith(("C.", "POSIX.")):
        return ""
    code = tag.split(".")[0].split("@")[0].split(":")[0].replace("-", "_").lower()
    return code.split("_")[0] if code else ""


def _from_environment(env: Mapping[str, str]) -> str:
    """Respeita a precedência de LC_ALL, LC_MESSAGES, LANGUAGE e LANG."""
    for key in ("LC_ALL", "LC_MESSAGES"):
        value = env.get(key, "")
        if value:
            return _language_of(value)
    language = env.get("LANGUAGE", "")
    if language:
        for tag in language.split(":"):
            code = _language_of(tag)
            if code in SUPPORTED:
                return code
        if language.strip():
            return _language_of(language.split(":")[0])
    return _language_of(env.get("LANG", ""))


def language(env: Optional[Mapping[str, str]] = None) -> str:
    """Código do idioma em uso ('pt' ou 'en', com 'en' como reserva)."""
    code = _from_environment(os.environ if env is None else env)
    if not code:
        try:
            name = _locale.getlocale(_locale.LC_MESSAGES)[0] or _locale.getlocale()[0] or ""
        except (AttributeError, TypeError, ValueError):
            name = ""
        code = _language_of(name)
    return code if code in SUPPORTED else FALLBACK


def localized(pt: str, en: str) -> dict:
    """Texto que será escolhido conforme o locale na hora de mostrar."""
    return {"pt": pt, "en": en}


def pick(value: Any) -> str:
    """Resolve um texto simples ou um mapa de traduções para o idioma do sistema."""
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        code = language()
        chosen = value.get(code) or value.get(FALLBACK)
        if chosen is None:
            chosen = next(iter(value.values()), "")
        return str(chosen)
    return str(value or "")
