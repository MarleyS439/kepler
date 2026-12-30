"""
Limpeza completa dos dados gerados pelo uso do Kepler (conversas, memória, notas, logs e caches).

Regra inegociável: NUNCA remove modelos baixados (`modelos/`, modelos do Ollama/llamafile ou vozes Piper),
nem arquivos de configuração do aplicativo (`settings.json`, `mcp.json`, `remote_devices.json`).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict, Optional

from config.paths import BASE_DIR

# Pastas e arquivos preservados sempre (modelos e configurações de integração)
PRESERVED_NAMES = frozenset({
    "modelos",
    "settings.json",
    "mcp.json",
    "remote_devices.json",
})

# Pastas de dados/temporários cujo conteúdo deve ser esvaziado (mantendo a estrutura esperada)
_CLEAR_DIRS = (
    "historico",
    "scratch",
    "undo",
    "screenshots",
    "avaliacoes",
    "conversas",
)

# Arquivos individuais de dados/logs/memória criados pelo uso geral
_DELETE_FILES = (
    "memoria.db",
    "memoria.db-wal",
    "memoria.db-shm",
    "notes.txt",
    "input_history",
    "audit.log",
    "perf.log",
    "cloudflare_uso.json",
    "knowledge.json",
    "knowledge.json.migrado",
)


def _clear_directory(folder: Path) -> int:
    """Remove todos os itens dentro de uma pasta de dados, mantendo a pasta vazia."""
    if not folder.is_dir():
        return 0
    removed = 0
    for child in list(folder.iterdir()):
        try:
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


def delete_all_user_data(base_dir: Optional[Path] = None) -> Dict[str, int]:
    """
    Apaga todos os dados anotados/registrados pelo modelo e criados pelo app em `base_dir`,
    preservando `modelos/` e as configurações principais.

    Retorna um resumo com a contagem de itens removidos.
    """
    root = Path(base_dir) if base_dir is not None else BASE_DIR
    using_default_root = base_dir is None or root.resolve() == BASE_DIR.resolve()

    if using_default_root:
        from core import feedback
        from memory import conversations, instructions, preferences
        from memory.active_context import active_context
        from memory.fast_cache import fast_cache
        from memory.memory import reset_history
        from memory.recall import recall

        # Fecha o SQLite antes de remover memoria.db / -wal / -shm
        try:
            recall.close()
            recall.last = None
            recall.last_question = ""
        except Exception:
            pass
        try:
            conversations.new_conversation()
        except Exception:
            pass
        try:
            active_context.clear()
        except Exception:
            pass
        try:
            fast_cache.clear()
        except Exception:
            pass
        try:
            preferences.clear()
            instructions.clear()
        except Exception:
            pass
        try:
            feedback.clear()
        except Exception:
            pass
        try:
            reset_history()
        except Exception:
            pass

    removed_files = 0
    removed_dir_items = 0

    if root.is_dir():
        for name in _DELETE_FILES:
            if name in PRESERVED_NAMES:
                continue
            target = root / name
            try:
                if target.is_file() or target.is_symlink():
                    target.unlink(missing_ok=True)
                    removed_files += 1
            except OSError:
                continue

        for name in _CLEAR_DIRS:
            if name in PRESERVED_NAMES:
                continue
            removed_dir_items += _clear_directory(root / name)

    return {"files": removed_files, "items": removed_dir_items}
