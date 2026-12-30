"""
Cache rápido de sessão e localizador instantâneo de código para o modo kp code.

Evita rodadas extras de descoberta (list_dir / search_files) quando a pergunta cita arquivos ou
símbolos do repositório atual, e reaproveita leituras recentes enquanto nada for alterado.
"""

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_CACHE_TTL = 30.0
_IGNORED_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", "node_modules", ".ruff_cache", ".pytest_cache", "dist", "build"})

_FILE_TOKEN_RE = re.compile(r"\b[\w./-]+\.(?:py|qml|js|ts|tsx|jsx|html|css|sh|json|toml|yaml|yml|md|rs|go|c|cpp|h|java)\b")
_IDENT_RE = re.compile(r"\b(?:[a-z]+_[a-z0-9_]+|[A-Z][a-zA-Z0-9]{2,})\b")
_CODE_ASK_RE = re.compile(
    r"\b(?:valida|valide|validar|como funciona|onde fica|onde est[aá]|analis[ae]|explique|verifique|bug|erro|c[oó]digo|fun[cç][aã]o|classe|m[eé]todo)\b",
    re.IGNORECASE,
)

_READ_FS_ACTIONS = frozenset({"read", "list", "search", "scan", "read_file", "list_dir", "search_files", "search_text"})
_WRITE_FS_ACTIONS = frozenset({"write", "edit", "append", "undo", "write_file", "edit_file", "delete_file", "create_dir"})


class CodeSessionCache:
    """Cache em memória de leituras e buscas em código, invalidado em qualquer escrita."""

    def __init__(self) -> None:
        self._entries: Dict[Tuple[str, str], Tuple[float, str]] = {}

    def invalidate(self) -> None:
        """Limpa o cache após qualquer alteração de arquivo ou comando de escrita."""
        self._entries.clear()

    @staticmethod
    def _is_cacheable(name: str, args: Dict[str, Any]) -> bool:
        if name == "filesystem":
            return args.get("action") in _READ_FS_ACTIONS
        if name == "terminal" and args.get("action") == "exec":
            from core.code_tools import check_command_safety

            return check_command_safety(str(args.get("command") or ""))[0] == "allow"
        return False

    @staticmethod
    def _is_mutating(name: str, args: Dict[str, Any]) -> bool:
        if name == "filesystem":
            return args.get("action") in _WRITE_FS_ACTIONS
        if name == "terminal" and args.get("action") == "exec":
            from core.code_tools import check_command_safety

            return check_command_safety(str(args.get("command") or ""))[0] != "allow"
        return False

    def get(self, name: str, args: Dict[str, Any], key: str) -> Optional[str]:
        if not self._is_cacheable(name, args):
            return None
        hit = self._entries.get((name, f"{os.getcwd()}:{key}"))
        if not hit:
            return None
        ts, value = hit
        if time.monotonic() - ts > _CACHE_TTL:
            self._entries.pop((name, f"{os.getcwd()}:{key}"), None)
            return None
        return value

    def put(self, name: str, args: Dict[str, Any], key: str, result: str) -> None:
        if self._is_mutating(name, args):
            self.invalidate()
            return
        if self._is_cacheable(name, args) and result and not result.startswith(("Erro", "Aviso")):
            if len(self._entries) > 64:
                self._entries.clear()
            self._entries[(name, f"{os.getcwd()}:{key}")] = (time.monotonic(), result)


code_cache = CodeSessionCache()


def _rg_files(cwd: str) -> List[str]:
    try:
        proc = subprocess.run(
            ["rg", "--files", "--hidden", "--glob", "!.git", "--glob", "!.venv", "--glob", "!node_modules"],
            cwd=cwd, capture_output=True, text=True, timeout=0.4, check=False,
        )
        if proc.returncode in (0, 1):
            return [line for line in proc.stdout.splitlines() if line]
    except (OSError, subprocess.TimeoutExpired):
        pass
    found: List[str] = []
    root = Path(cwd)
    for path in root.rglob("*"):
        if any(part in _IGNORED_DIRS for part in path.parts):
            continue
        if path.is_file():
            found.append(str(path.relative_to(root)))
            if len(found) >= 500:
                break
    return found


def _rg_symbol(symbol: str, cwd: str) -> List[str]:
    try:
        proc = subprocess.run(
            ["rg", "-n", "--no-heading", "--max-count", "2", "-F", symbol,
             "--glob", "!.git", "--glob", "!.venv", "--glob", "!node_modules"],
            cwd=cwd, capture_output=True, text=True, timeout=0.4, check=False,
        )
        if proc.returncode == 0:
            return [line[:140] for line in proc.stdout.splitlines()[:6]]
    except (OSError, subprocess.TimeoutExpired):
        try:
            proc = subprocess.run(
                ["grep", "-rnF", "-m", "2", "--exclude-dir=.git", "--exclude-dir=.venv", "--exclude-dir=node_modules", symbol, "."],
                cwd=cwd, capture_output=True, text=True, timeout=0.6, check=False,
            )
            if proc.returncode == 0:
                return [line.removeprefix("./")[:140] for line in proc.stdout.splitlines()[:6]]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return []


def locate_code_hints(query: str, cwd: Optional[str] = None) -> str:
    """
    Localiza rapidamente arquivos e símbolos citados na pergunta dentro do diretório atual.
    Retorna texto curto com as pistas ou vazio se nada específico foi pedido.
    """
    if not query or not _CODE_ASK_RE.search(query) and not _FILE_TOKEN_RE.search(query) and not _IDENT_RE.search(query):
        return ""
    base = cwd or os.getcwd()
    files = _FILE_TOKEN_RE.findall(query)
    idents = [tok for tok in _IDENT_RE.findall(query) if len(tok) >= 4][:3]
    if not files and not idents:
        return ""

    hints: List[str] = []
    if files:
        repo_files = _rg_files(base)
        matched_paths: List[str] = []
        for target in files[:4]:
            needle = target.lower()
            for rel in repo_files:
                if rel.lower().endswith(needle) or needle in rel.lower():
                    if rel not in matched_paths:
                        matched_paths.append(rel)
                    if len(matched_paths) >= 6:
                        break
        if matched_paths:
            hints.append("Arquivos correspondentes: " + ", ".join(matched_paths))

    occurrences: List[str] = []
    for sym in idents:
        for line in _rg_symbol(sym, base):
            if line not in occurrences:
                occurrences.append(line)
            if len(occurrences) >= 6:
                break
        if len(occurrences) >= 6:
            break
    if occurrences:
        hints.append("Ocorrências no código:\n" + "\n".join(occurrences))

    return "\n".join(hints)
