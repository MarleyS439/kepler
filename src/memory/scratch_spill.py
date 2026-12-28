"""
Spill-to-scratch para saídas grandes de ferramentas.

Evita explosão de tokens: saídas acima de SPILL_THRESHOLD_CHARS são salvas em
~/.voice_assistant/scratch/<run_id>_<n>.txt (permissão 0600) e apenas um digest
compacto com referência (ref_id) é enviado ao modelo.
"""

import os
import re
from pathlib import Path
from typing import Optional, Tuple

from config.paths import SCRATCH_DIR

SPILL_THRESHOLD_CHARS = 900
PROVIDER_SPILL_THRESHOLDS = {
    "groq": 900,
    "local": 2800,
    "gemini": 3200,
    "claude": 3200,
    "openai": 3200,
}
DIGEST_HEAD_CHARS = 420
DIGEST_TAIL_CHARS = 220
MAX_SCRATCH_FILES = 60
_REF_RE = re.compile(r"^[A-Za-z0-9_-]{3,40}$")


def spill_threshold_for(provider: str = "local") -> int:
    """Limiar de spill por provedor: preserva resultados inteiros para o modelo local sem estourar o TPM do Groq."""
    return PROVIDER_SPILL_THRESHOLDS.get(provider or "local", SPILL_THRESHOLD_CHARS)


def _cleanup_old() -> None:
    """Mantém no máximo MAX_SCRATCH_FILES arquivos de spill mais recentes."""
    if not SCRATCH_DIR.exists():
        return
    files = sorted(SCRATCH_DIR.glob("spill_*.txt"), key=lambda p: p.stat().st_mtime)
    for old in files[:-MAX_SCRATCH_FILES]:
        try:
            old.unlink(missing_ok=True)
        except OSError:
            pass


def spill_tool_output(
    run_id: str,
    seq: int,
    tool_name: str,
    content: str,
    threshold: Optional[int] = None,
) -> Tuple[str, Optional[str]]:
    """
    Salva saídas grandes no scratch e devolve (texto_compacto, ref_id).
    Se a saída já for pequena (<= threshold), devolve (content, None).
    """
    limit = SPILL_THRESHOLD_CHARS if threshold is None else max(400, int(threshold))
    if len(content) <= limit:
        return content, None

    head_chars = DIGEST_HEAD_CHARS if limit <= SPILL_THRESHOLD_CHARS else min(1800, int(limit * 0.65))
    tail_chars = DIGEST_TAIL_CHARS if limit <= SPILL_THRESHOLD_CHARS else min(600, int(limit * 0.25))
    safe_run = re.sub(r"[^A-Za-z0-9_-]", "", run_id or "run")[:12] or "run"
    safe_tool = re.sub(r"[^A-Za-z0-9_-]", "", tool_name or "tool")[:16] or "tool"
    ref_id = f"spill_{safe_run}_{seq}_{safe_tool}"
    path = SCRATCH_DIR / f"{ref_id}.txt"
    try:
        SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        _cleanup_old()
    except OSError:
        # Fallback: trunca em memória sem perder o limite de tokens
        return (
            content[:head_chars]
            + f"\n... [{len(content) - head_chars - tail_chars} chars omitidos] ...\n"
            + content[-tail_chars:],
            None,
        )

    head = content[:head_chars].rstrip()
    tail = content[-tail_chars:].lstrip()
    omitted = max(0, len(content) - len(head) - len(tail))
    digest = (
        f"{head}\n"
        f"... [{omitted} chars salvos | ref={ref_id} | total={len(content)} chars] ...\n"
        f"{tail}"
    )
    return digest, ref_id


def read_scratch(ref_id: str, offset: int = 0, limit: int = 1200, grep: str = "") -> str:
    """Lê um trecho (offset/limit) ou busca por termo/regex em um arquivo de spill."""
    if not _REF_RE.match(ref_id or ""):
        return f"Referência inválida: '{ref_id}'."
    path: Path = SCRATCH_DIR / f"{ref_id}.txt"
    if not path.is_file():
        return f"Arquivo de scratch '{ref_id}' não encontrado ou expirado."
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"Erro ao ler scratch '{ref_id}': {exc}"

    if grep:
        try:
            rx = re.compile(grep, re.IGNORECASE)
        except re.error:
            rx = re.compile(re.escape(grep), re.IGNORECASE)
        hits = [f"{i + 1}: {line}" for i, line in enumerate(data.splitlines()) if rx.search(line)]
        if not hits:
            return f"Nenhuma linha correspondeu a '{grep}' em {ref_id}."
        joined = "\n".join(hits[:40])
        return joined[:limit] + ("..." if len(joined) > limit else "")

    start = max(0, int(offset))
    end = start + max(1, min(int(limit), 4000))
    chunk = data[start:end]
    return f"[{ref_id} {start}:{min(end, len(data))}/{len(data)}]\n{chunk}"
