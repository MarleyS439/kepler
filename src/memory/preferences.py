"""
Preferências que a pessoa pede para o assistente lembrar, como "eu prefiro respostas curtas" ou "eu uso o Kate".

Entram no system prompt de todas as conversas. Entrar só quando parecem relevantes mudaria o começo do prompt a
cada pergunta, e o Ollama perderia o que já processou dele; por isso são poucas e curtas, e o prompt só muda
quando uma preferência muda. Só a própria pessoa as cria, por comando ou por frase: nem o modelo nem o conteúdo
de páginas e arquivos escrevem aqui.
"""

from typing import List

from core import settings

MAX_ITEMS = 12
MAX_CHARS = 140


def load() -> List[str]:
    saved = settings.load().get("preferences")
    return [str(item) for item in saved if isinstance(item, str) and item.strip()][:MAX_ITEMS] if isinstance(saved, list) else []


def _clean(text: str) -> str:
    text = " ".join("".join(c for c in text if c.isprintable()).split()).strip(" .")
    if text[:1].islower():
        text = text[0].upper() + text[1:]
    return text[:MAX_CHARS]


def add(text: str) -> str:
    """Guarda uma preferência e retorna uma mensagem para mostrar. Repetida ou além do limite, não entra."""
    text = _clean(text)
    items = load()
    if len(text) < 3:
        return "Diga a preferência, por exemplo: /preferencias prefiro respostas curtas."
    if any(item.lower() == text.lower() for item in items):
        return f"Já sei disso: {text}."
    if len(items) >= MAX_ITEMS:
        return f"Já guardo {MAX_ITEMS} preferências. Apague uma com /preferencias apagar N antes."
    settings.save(preferences=[*items, text])
    return f"Vou lembrar: {text}."


def remove(number: int) -> bool:
    """Apaga a preferência pela posição na lista, a partir de 1."""
    items = load()
    if not 1 <= number <= len(items):
        return False
    del items[number - 1]
    settings.save(preferences=items)
    return True


def clear() -> None:
    settings.save(preferences=[])
