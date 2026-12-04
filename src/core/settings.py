"""
Preferências persistentes do usuário (~/.voice_assistant/settings.json).

Guarda apenas escolhas explícitas (tema, modelo, nome do assistente, local...), para que sobrevivam entre sessões.
"""

import json
from typing import Any, Dict

from config.paths import BASE_DIR

SETTINGS_FILE = BASE_DIR / "settings.json"


def load() -> Dict[str, Any]:
    """Lê as preferências salvas; arquivo ausente ou corrompido equivale a nenhuma preferência."""
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(**changes: Any) -> None:
    """Atualiza somente as chaves informadas, gravando de forma atômica."""
    data = {**load(), **changes}
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        # Pode conter o endereço do usuário
        tmp.chmod(0o600)
        tmp.replace(SETTINGS_FILE)
    except OSError:
        pass
