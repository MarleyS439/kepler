"""Localiza um navegador baseado no Chromium, usado para ler páginas da web e abrir o Gemini na tela."""

import shutil
from typing import Optional


def find_chromium() -> Optional[str]:
    """Navegador baseado no Chromium; o nome do binário muda conforme a distribuição."""
    names = ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "brave-browser", "brave", "microsoft-edge")
    return next(filter(None, map(shutil.which, names)), None)
