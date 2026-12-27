"""
Sanitização de segredos antes de envio para provedores em nuvem e controle de rota privada.
"""

import re
import threading
from typing import Any, Dict, List

_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
)
_KNOWN_TOKEN_RE = re.compile(
    r"\b("
    r"AIza[0-9A-Za-z_\-]{20,}|"
    r"sk-[0-9A-Za-z_\-]{16,}|"
    r"gsk_[0-9A-Za-z_\-]{16,}|"
    r"ghp_[0-9A-Za-z]{20,}|"
    r"github_pat_[0-9A-Za-z_]{20,}|"
    r"xox[baprs]-[0-9A-Za-z\-]{10,}|"
    r"AKIA[0-9A-Z]{16}"
    r")\b"
)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{16,}", re.IGNORECASE)
_KV_SECRET_RE = re.compile(
    r"((?:api[_-]?key|secret|password|passwd|senha|access[_-]?token|refresh[_-]?token|token)"
    r"\s*[:=]\s*['\"]?)([^\s'\",;]{6,})",
    re.IGNORECASE,
)

_lock = threading.Lock()
_sensitive_turn = False


def reset_sensitive_turn() -> None:
    global _sensitive_turn
    with _lock:
        _sensitive_turn = False


def mark_sensitive_turn() -> None:
    """Marca o turno atual como sensível: força rota local (Ollama), sem nuvem."""
    global _sensitive_turn
    with _lock:
        _sensitive_turn = True


def is_sensitive_turn() -> bool:
    with _lock:
        return _sensitive_turn


def scrub_secrets(text: str) -> str:
    """Mascara chaves de API, tokens, senhas e chaves privadas antes de enviar para nuvem."""
    if not text:
        return text
    cleaned = _PRIVATE_KEY_RE.sub("[***PRIVATE_KEY***]", text)
    cleaned = _KNOWN_TOKEN_RE.sub("***", cleaned)
    cleaned = _BEARER_RE.sub(r"\1***", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1***", cleaned)
    return cleaned


def scrub_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Retorna cópia higienizada das mensagens para envio a APIs externas."""
    out: List[Dict[str, Any]] = []
    for msg in messages:
        copied = dict(msg)
        if isinstance(copied.get("content"), str):
            copied["content"] = scrub_secrets(copied["content"])
        out.append(copied)
    return out
