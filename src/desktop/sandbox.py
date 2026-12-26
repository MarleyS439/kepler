"""
Sandbox isolado para testar trechos de código gerados na conversa (Python, Bash, JS, Java).

Executa em diretório temporário com tempo limite curto, sem alterar o workspace do usuário.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

TIMEOUT_SECONDS = 10
MAX_OUTPUT_CHARS = 4000

_ALIASES = {
    "py": "python",
    "python3": "python",
    "sh": "bash",
    "zsh": "bash",
    "js": "javascript",
    "node": "javascript",
}
SUPPORTED_LANGUAGES = frozenset({"python", "bash", "javascript", "java"})


def normalize_language(language: str) -> str:
    lang = (language or "").strip().lower()
    return _ALIASES.get(lang, lang)


def is_supported(language: str) -> bool:
    return normalize_language(language) in SUPPORTED_LANGUAGES


def _safe_env() -> Dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": tempfile.gettempdir(),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
    }


def _command_for(lang: str, code: str, folder: Path) -> List[str]:
    if lang == "python":
        target = folder / "main.py"
        target.write_text(code, encoding="utf-8")
        return [sys.executable, "-I", str(target)]
    if lang == "bash":
        target = folder / "script.sh"
        target.write_text(code, encoding="utf-8")
        return ["bash", str(target)]
    if lang == "javascript":
        if not shutil.which("node"):
            raise FileNotFoundError("Node.js não está instalado neste sistema.")
        target = folder / "main.js"
        target.write_text(code, encoding="utf-8")
        return ["node", str(target)]
    if lang == "java":
        if not shutil.which("java"):
            raise FileNotFoundError("Java (JDK) não está instalado neste sistema.")
        match = re.search(r"\bpublic\s+class\s+(\w+)", code)
        name = match[1] if match else "Main"
        target = folder / f"{name}.java"
        target.write_text(code, encoding="utf-8")
        return ["java", str(target)]
    raise ValueError(f"Linguagem não suportada no sandbox: {lang}")


def run_code(code: str, language: str) -> Dict[str, Any]:
    """Executa o código em diretório temporário isolado e retorna saída, status e duração."""
    lang = normalize_language(language)
    if lang not in SUPPORTED_LANGUAGES:
        return {"ok": False, "supported": False, "output": f"Execução não suportada para '{language}'.", "exit_code": -1, "duration_ms": 0}
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="kepler-sandbox-") as tmp:
        try:
            cmd = _command_for(lang, code, Path(tmp))
            proc = subprocess.run(
                cmd, cwd=tmp, env=_safe_env(), capture_output=True, text=True, timeout=TIMEOUT_SECONDS, stdin=subprocess.DEVNULL,
            )
            elapsed = int((time.monotonic() - started) * 1000)
            combined = "\n".join(part for part in (proc.stdout.rstrip(), proc.stderr.rstrip()) if part).strip()
            if len(combined) > MAX_OUTPUT_CHARS:
                combined = combined[:MAX_OUTPUT_CHARS] + "\n... [saída truncada]"
            return {
                "ok": proc.returncode == 0,
                "supported": True,
                "output": combined or "(sem saída)",
                "exit_code": proc.returncode,
                "duration_ms": elapsed,
            }
        except subprocess.TimeoutExpired:
            elapsed = int((time.monotonic() - started) * 1000)
            return {
                "ok": False,
                "supported": True,
                "output": f"Tempo limite de {TIMEOUT_SECONDS}s excedido no sandbox.",
                "exit_code": -1,
                "duration_ms": elapsed,
            }
        except (FileNotFoundError, OSError, ValueError) as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            return {"ok": False, "supported": True, "output": str(exc), "exit_code": -1, "duration_ms": elapsed}
