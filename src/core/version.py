"""
Versão do Kepler, em um lugar só: terminal, janela, relatórios e avaliações.

A versão acompanha a etiqueta do Git (v1.1.0). O commit é lido do repositório quando ele existe; numa
instalação feita pelo instalador (cópia sem .git), a versão continua valendo e o commit fica vazio.
"""

import platform
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

VERSION = "1.1.0"
REPOSITORY = "https://github.com/MarleyS439/kepler"
LICENSE = "GPL-3.0 ou posterior"

_ROOT = Path(__file__).resolve().parents[2]


def short() -> str:
    """Versão como aparece na tela, por exemplo 'v1.1.0'."""
    return f"v{VERSION}"


@lru_cache(maxsize=1)
def commit() -> str:
    """Começo do commit instalado, ou vazio quando a cópia não veio de um repositório Git."""
    git = _ROOT / ".git"
    try:
        # Em worktrees e submódulos, .git é um arquivo que aponta para a pasta real
        if git.is_file():
            pointer = git.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir:"):
                return ""
            git = Path(pointer[7:].strip())
            if not git.is_absolute():
                git = (_ROOT / git).resolve()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            head = (git / head[5:]).read_text(encoding="utf-8").strip()
        return head[:7]
    except (OSError, ValueError):
        return ""


def full() -> str:
    """Versão com o commit, quando há um: 'v1.1.0 (abc1234)'."""
    return f"{short()} ({commit()})" if commit() else short()


def system() -> str:
    """Sistema e arquitetura em que o Kepler está rodando."""
    return f"{platform.system()} {platform.release()} · {platform.machine()}"


def info() -> Dict[str, Any]:
    """Tudo o que a tela de versão mostra, pronto para a janela e para os relatórios."""
    return {
        "version": VERSION,
        "label": short(),
        "full": full(),
        "commit": commit(),
        "python": platform.python_version(),
        "system": system(),
        "license": LICENSE,
        "repository": REPOSITORY,
    }
