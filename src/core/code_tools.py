"""
Toolkit unificado de codificação, guardrails, diffs e undo para o modo Kepler Code.

Projetado para depender apenas da biblioteca padrão do Python (e `rg` opcional), podendo ser importado
tanto pelo processo principal do Kepler (`.venv`) quanto pelo worker isolado do Antigravity SDK
(`.venv-antigravity`), funcionando 100% offline com Ollama/llamafile ou online com APIs.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Modos de aprovação do Kepler Code:
# - "ask":       pede aprovação com diff para edições/escritas e para comandos shell mutantes
# - "auto-edit": aplica edições/escritas dentro do workspace automaticamente (com diff + undo) e pede aprovação só para comandos mutantes
# - "plan":      somente leitura (bloqueia qualquer escrita/edição e comandos mutantes)
APPROVAL_MODES = ("ask", "auto-edit", "plan")

_SKIP_DIRS = frozenset({
    ".git", ".venv", ".venv-antigravity", "venv", "__pycache__",
    "node_modules", ".ruff_cache", ".pytest_cache", ".mypy_cache", "dist", "build",
})

# Bloqueios inegociáveis de escalação de privilégio e comandos destrutivos
_HARD_BLOCK_CMD_RE = re.compile(
    r"(?:^|[\s;|&`/\\])(?:sudo|su|pkexec|doas|run0)\b|"
    r"(?:^|[\s;|&`/\\])r['\"]?m\s+.*(-[a-zA-Z]*[rfRF]|--recursive|--force)\s+(?:/|~|\$HOME|\$\{HOME\}|\.\.?)(?:\s|$|[;|&/])|"
    r"(?:^|[\s;|&`/\\])(?:mkfs(?:\.[a-z0-9]+)?|wipefs|fdisk|parted|sfdisk|shutdown|reboot|poweroff|halt)\b|"
    r"\bdd\s+.*of=/dev/|"
    r"\bchmod\s+(-[a-zA-Z]*R[a-zA-Z]*\s+)?0*777\s+/|"
    r"\bchown\s+-[a-zA-Z]*R[a-zA-Z]*\s+.*\s+/|"
    r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:|"
    r"\b(?:curl|wget)\b[^|;\n]*\|\s*(?:[a-z]*sh|python3?|perl|ruby|node)\b|"
    r"\b(?:bash|sh|zsh|dash)\s*<\s*\(\s*(?:curl|wget)\b|"
    r"\bfind\b.*\s-(?:delete|exec|execdir|ok|okdir|fprint|fprintf|fls)\b|"
    r"/etc/(?:shadow|sudoers|passwd|gshadow|ssl/private)|"
    r"/proc/(?:\d+|self)/environ\b|"
    r"(?:^|[\s/'\"])\.env(?:\.[A-Za-z0-9_-]+)?(?:\s|$|['\"/])|"
    r"~/\.(?:ssh|gnupg|aws|netrc|pgpass)|"
    r"/\.ssh/|/\.gnupg/|/\.netrc\b|/\.pgpass\b|kwallet|"
    r"\bgit\b.*\s(?:-c|--config-env)(?:\s|=)|"
    r"\bgit\b.*\s--(?:output|ext-diff|textconv)(?:\s|=)",
    re.IGNORECASE,
)

# Inspeções de leitura e testes automatizados seguros (executam sem pedir aprovação)
_READONLY_CMD_RE = re.compile(
    r"^\s*(?:git\s+(?:status|diff|log|branch|show|rev-parse)|"
    r"ls(?:\s+-[lahtr1]+)?|pwd|whoami|uname|cat|head|tail|wc|rg|grep|find|which|file|stat|"
    r"python3?\s+-m\s+(?:py_compile|unittest|pytest)|pytest|ruff\s+check|qmllint|"
    r"npm\s+test|cargo\s+(?:check|test)|go\s+test)\b",
    re.IGNORECASE,
)

_PRIVATE_PATH_RE = re.compile(
    r"(?:^|/)(?:\.ssh|\.gnupg|\.aws|\.kube|\.config/kwallet|\.env(?:\..+)?|"
    r"\.netrc|\.pgpass|\.bashrc|\.bash_profile|\.profile|\.zshrc|\.zshenv|"
    r"\.git/(?:hooks|config)|id_rsa|id_ed25519|id_ecdsa|id_dsa|authorized_keys)$|"
    r"\.(?:pem|p12|pfx|kdbx)$|"
    r"^/etc/(?:shadow|sudoers|passwd|gshadow|ssl/private)|"
    r"^/proc/(?:\d+|self)/environ$",
    re.IGNORECASE,
)

_CRITICAL_WRITE_NAMES = frozenset({
    ".bashrc", ".bash_profile", ".bash_login", ".profile",
    ".zshrc", ".zshenv", ".pam_environment", "authorized_keys",
})

UNDO_DIR = Path.home() / ".voice_assistant" / "undo"
CODE_UNDO_LOG = UNDO_DIR / "code_history.json"
MAX_UNDO_ENTRIES = 20


def is_private_path_str(raw_path: str) -> bool:
    """Bloqueia leitura/escrita de segredos, chaves SSH, KWallet e arquivos críticos do sistema."""
    text = (raw_path or "").strip()
    if not text or "\x00" in text:
        return True
    expanded = os.path.expanduser(text)
    normalized = expanded.replace("\\", "/")
    if _PRIVATE_PATH_RE.search(normalized):
        return True
    parts_low = {p.lower() for p in normalized.split("/") if p}
    if parts_low & {".ssh", ".gnupg", ".aws", ".kube", "kwallet"}:
        return True
    if "/.git/hooks/" in normalized.lower() or normalized.lower().endswith("/.git/config"):
        return True
    return False


def is_critical_write_target(fp: Path) -> bool:
    if fp.name in _CRITICAL_WRITE_NAMES:
        return True
    norm = str(fp).replace("\\", "/").lower()
    if "/.git/hooks/" in norm or norm.endswith("/.git/config") or norm.endswith("/.git/hooks"):
        return True
    return False


def check_command_safety(command: str, *, approval_mode: str = "ask") -> Tuple[str, str]:
    """Classifica um comando shell em ('block' | 'confirm' | 'allow', motivo).

    - 'block': recusado imediatamente (sudo, destrutivo, pipe remoto para shell, arquivos críticos,
               ou comando mutante quando approval_mode == 'plan').
    - 'allow': inspeção de leitura ou teste automatizado seguro.
    - 'confirm': requer aprovação humana explícita antes de executar.
    """
    cmd = (command or "").strip()
    if not cmd:
        return "block", "Comando vazio."
    if _HARD_BLOCK_CMD_RE.search(cmd):
        return "block", "Comando bloqueado por segurança (escalação de privilégio, comando destrutivo ou caminho sensível)."
    if any(sep in cmd for sep in (";", "&&", "||", "`", "$(", "<(", ">(", "\n", "\r")):
        if approval_mode == "plan":
            return "block", "Modo somente leitura (plan): comandos encadeados estão bloqueados."
        return "confirm", "Comando encadeado exige aprovação."
    if any(ch in cmd for ch in (">", "<", "|")):
        if approval_mode == "plan":
            return "block", "Modo somente leitura (plan): redirecionamentos ou pipes estão bloqueados."
        return "confirm", "Redirecionamento ou pipe exige aprovação."
    if _READONLY_CMD_RE.match(cmd):
        if re.search(r"\bfind\b", cmd, re.IGNORECASE) and re.search(
            r"\s-(?:delete|exec|execdir|ok|okdir|fprint|fprintf|fls)\b", cmd, re.IGNORECASE
        ):
            return "block", "Opção perigosa em find bloqueada."
        return "allow", "Inspeção/teste seguro."
    if approval_mode == "plan":
        return "block", "Modo somente leitura (plan): apenas comandos de leitura/teste são permitidos."
    return "confirm", "Execução de comando mutante exige aprovação."


def resolve_workspace_path(workspace_root: Path, raw_path: str) -> Tuple[Path, Path]:
    """Retorna (candidato_nao_resolvido, caminho_resolvido)."""
    ws = workspace_root.resolve()
    raw = Path(os.path.expanduser(raw_path))
    candidate = raw if raw.is_absolute() else (ws / raw)
    return candidate, candidate.resolve()


def is_inside_workspace(fp: Path, workspace_root: Path) -> bool:
    try:
        return fp.is_relative_to(workspace_root.resolve())
    except ValueError:
        return False


def check_write_safety(
    raw_path: str,
    workspace_root: Path,
    *,
    approval_mode: str = "ask",
) -> Tuple[str, str, Optional[Path]]:
    """Valida se uma escrita/edição em `raw_path` é bloqueada, exige confirmação ou é automática."""
    if is_private_path_str(raw_path):
        return "block", "Bloqueado por segurança: caminho sensível/privado.", None
    candidate, fp = resolve_workspace_path(workspace_root, raw_path)
    if is_private_path_str(str(fp)) or is_critical_write_target(fp):
        return "block", "Bloqueado por segurança: arquivo protegido do sistema ou Git.", None
    if not is_inside_workspace(fp, workspace_root):
        return "block", "Bloqueado: escrita restrita ao workspace do projeto.", None
    if candidate.is_symlink() and not is_inside_workspace(candidate.resolve(), workspace_root):
        return "block", "Bloqueado: link simbólico aponta para fora do workspace.", None
    if approval_mode == "plan":
        return "block", "Modo somente leitura (plan): alterações de arquivo estão desativadas. Use /approval ask ou auto-edit.", fp
    if approval_mode == "auto-edit":
        return "allow", "Edição automática dentro do workspace.", fp
    return "confirm", "Alteração de arquivo aguarda aprovação.", fp


def unified_diff_preview(path_label: str, old_text: str, new_text: str, *, max_lines: int = 36) -> str:
    """Gera um unified diff compacto para revisão humana antes ou depois da escrita."""
    diff = list(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=f"a/{path_label}",
            tofile=f"b/{path_label}",
            lineterm="",
            n=2,
        )
    )
    if not diff:
        return "(sem alterações)"
    if len(diff) > max_lines:
        extra = len(diff) - max_lines
        return "\n".join(diff[:max_lines]) + f"\n… (+{extra} linhas de diff)"
    return "\n".join(diff)


def save_undo_snapshot(fp: Path, existed: bool, original_text: str = "") -> None:
    """Salva backup da versão anterior de um arquivo para desfazer com /undo ou undo_edit."""
    try:
        UNDO_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(UNDO_DIR, 0o700)
        stamp = int(time.time() * 1000)
        backup_path = ""
        if existed:
            bfile = UNDO_DIR / f"code-{stamp}-{fp.name}"
            fd = os.open(str(bfile), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(original_text)
            backup_path = str(bfile)
        history: List[Dict[str, Any]] = []
        if CODE_UNDO_LOG.is_file():
            try:
                history = json.loads(CODE_UNDO_LOG.read_text(encoding="utf-8"))
                if not isinstance(history, list):
                    history = []
            except (OSError, ValueError):
                history = []
        history.append({
            "path": str(fp.resolve()),
            "existed": existed,
            "backup": backup_path,
            "ts": stamp,
        })
        # Limpa backups excedentes
        while len(history) > MAX_UNDO_ENTRIES:
            old = history.pop(0)
            bp = old.get("backup")
            if bp:
                Path(bp).unlink(missing_ok=True)
        fd = os.open(str(CODE_UNDO_LOG), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(history, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


def undo_last_edit(workspace_root: Optional[Path] = None) -> str:
    """Reverte a última edição/criação feita pelo Kepler Code (opcionalmente filtrando pelo workspace)."""
    if not CODE_UNDO_LOG.is_file():
        return "Nenhuma edição recente para desfazer."
    try:
        history = json.loads(CODE_UNDO_LOG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "Não consegui ler o histórico de edições."
    if not isinstance(history, list) or not history:
        return "Nenhuma edição recente para desfazer."

    idx = len(history) - 1
    if workspace_root is not None:
        ws = workspace_root.resolve()
        idx = next(
            (i for i in range(len(history) - 1, -1, -1) if is_inside_workspace(Path(history[i]["path"]), ws)),
            -1,
        )
        if idx < 0:
            return "Nenhuma edição recente neste workspace para desfazer."

    entry = history.pop(idx)
    target = Path(entry["path"])
    existed = bool(entry.get("existed"))
    backup = entry.get("backup") or ""
    try:
        if existed:
            if not backup or not Path(backup).is_file():
                return f"Backup da edição de {target.name} não encontrado."
            original = Path(backup).read_text(encoding="utf-8", errors="replace")
            target.parent.mkdir(parents=True, exist_ok=True)
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(str(target), flags, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(original)
            Path(backup).unlink(missing_ok=True)
            outcome = f"Edição revertida: {target}"
        else:
            target.unlink(missing_ok=True)
            outcome = f"Arquivo recém-criado removido: {target}"
    except OSError as exc:
        return f"Erro ao desfazer edição em {target}: {exc}"

    try:
        fd = os.open(str(CODE_UNDO_LOG), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(history, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass
    return outcome


def read_file_lines(
    workspace_root: Path,
    path: str,
    *,
    start_line: int = 1,
    end_line: int = 0,
    max_chars: int = 16000,
) -> str:
    """Lê um arquivo com números de linha, suportando faixas (start_line..end_line)."""
    if is_private_path_str(path):
        return "Bloqueado por segurança: arquivo sensível/privado."
    _, fp = resolve_workspace_path(workspace_root, path)
    if is_private_path_str(str(fp)) or not fp.is_file():
        return f"Arquivo não encontrado ou bloqueado: {path}"
    try:
        lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return f"Erro ao ler {path}: {exc}"
    total = len(lines)
    if total == 0:
        return f"[{fp.name}: arquivo vazio]"
    start = max(1, int(start_line or 1))
    end = total if not end_line or int(end_line) <= 0 else min(total, int(end_line))
    if start > total:
        return f"[{fp.name}: linha inicial {start} além do fim ({total} linhas)]"
    numbered = [f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1)]
    body = "\n".join(numbered)
    if len(body) > max_chars:
        body = body[:max_chars] + f"\n… [truncado; arquivo tem {total} linhas — use start_line/end_line]"
    header = f"[{fp.name} linhas {start}-{end} de {total}]"
    return f"{header}\n{body}"


def search_code(
    workspace_root: Path,
    query: str,
    *,
    glob: str = "",
    max_results: int = 40,
) -> str:
    """Busca rápida por texto/regex no workspace (usa ripgrep com fallback Python)."""
    term = (query or "").strip()
    if not term:
        return "Informe um termo de busca não vazio."
    ws = workspace_root.resolve()
    cap = max(1, min(int(max_results or 40), 100))

    cmd = [
        "rg", "-n", "--no-heading", "--max-count", "8",
        "--glob", "!.git", "--glob", "!.venv", "--glob", "!.venv-antigravity",
        "--glob", "!node_modules", "--glob", "!__pycache__", "--glob", "!.env*",
    ]
    if glob:
        cmd.extend(["--glob", glob])
    cmd.extend([term, "."])
    try:
        proc = subprocess.run(cmd, cwd=str(ws), capture_output=True, text=True, timeout=8, check=False)
        if proc.returncode in (0, 1):
            lines = [
                line[:200]
                for line in proc.stdout.splitlines()
                if line and not is_private_path_str(line.split(":", 1)[0])
            ]
            if not lines:
                return f"Nenhuma ocorrência encontrada para '{term}'."
            shown = lines[:cap]
            suffix = f"\n… (+{len(lines) - cap} ocorrências)" if len(lines) > cap else ""
            return "\n".join(shown) + suffix
    except (OSError, subprocess.TimeoutExpired):
        pass

    # Fallback puro Python quando `rg` não está instalado
    try:
        rx = re.compile(term, re.IGNORECASE)
    except re.error:
        rx = re.compile(re.escape(term), re.IGNORECASE)
    hits: List[str] = []
    for root, dirs, files in os.walk(ws):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for fn in sorted(files):
            fp = Path(root) / fn
            rel = str(fp.relative_to(ws))
            if is_private_path_str(rel) or is_private_path_str(str(fp)):
                continue
            if glob and not fp.match(glob):
                continue
            try:
                if fp.stat().st_size > 1_000_000:
                    continue
                for lineno, line in enumerate(fp.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{rel}:{lineno}: {line.strip()[:160]}")
                        if len(hits) >= cap:
                            return "\n".join(hits) + "\n… (limite de resultados atingido)"
            except OSError:
                continue
    return "\n".join(hits) if hits else f"Nenhuma ocorrência encontrada para '{term}'."


def list_project_files(workspace_root: Path, subdir: str = ".", *, max_items: int = 200) -> str:
    """Lista arquivos do workspace ignorando pastas de build/venv/git e arquivos privados."""
    if is_private_path_str(subdir):
        return f"Diretório bloqueado: {subdir}"
    _, base = resolve_workspace_path(workspace_root, subdir)
    if is_private_path_str(str(base)) or not base.is_dir() or not is_inside_workspace(base, workspace_root):
        return f"Diretório inválido ou fora do workspace: {subdir}"
    items: List[str] = []
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for fn in sorted(files):
            rel = os.path.relpath(os.path.join(root, fn), base)
            if is_private_path_str(rel):
                continue
            items.append(rel)
            if len(items) >= max_items:
                return "\n".join(items) + "\n… (truncado)"
    return "\n".join(items) if items else "(vazio)"


def git_info(workspace_root: Path) -> Dict[str, Any]:
    """Lê branch e contagem de arquivos modificados do repositório Git (se houver)."""
    ws = workspace_root.resolve()
    try:
        br = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(ws), capture_output=True, text=True, timeout=1.5, check=False,
        )
        if br.returncode != 0:
            return {"is_git": False, "branch": "", "dirty": 0}
        st = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(ws), capture_output=True, text=True, timeout=1.5, check=False,
        )
        dirty = len([line for line in st.stdout.splitlines() if line.strip()]) if st.returncode == 0 else 0
        return {"is_git": True, "branch": br.stdout.strip(), "dirty": dirty}
    except (OSError, subprocess.TimeoutExpired):
        return {"is_git": False, "branch": "", "dirty": 0}


def git_diff_summary(workspace_root: Path) -> str:
    """Resumo compacto de `git status -sb` e `git diff --stat` do workspace."""
    ws = workspace_root.resolve()
    try:
        st = subprocess.run(["git", "status", "-sb"], cwd=str(ws), capture_output=True, text=True, timeout=3, check=False)
        if st.returncode != 0:
            return "Este diretório não é um repositório Git."
        df = subprocess.run(["git", "diff", "--stat"], cwd=str(ws), capture_output=True, text=True, timeout=3, check=False)
        parts = [st.stdout.strip()]
        if df.stdout.strip():
            parts.append(df.stdout.strip())
        return "\n\n".join(p for p in parts if p) or "Árvore de trabalho limpa."
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"Não consegui ler o status Git: {exc}"


def workspace_summary(workspace_root: Path) -> str:
    """Contexto curto do projeto (~60-90 tokens) para situar o agente de código no início do turno."""
    ws = workspace_root.resolve()
    info = git_info(ws)
    try:
        entries = sorted(p.name + ("/" if p.is_dir() else "") for p in ws.iterdir() if p.name not in _SKIP_DIRS)[:18]
    except OSError:
        entries = []
    markers = {
        "pyproject.toml": "Python", "requirements.txt": "Python", "setup.py": "Python",
        "package.json": "Node/JS", "Cargo.toml": "Rust", "go.mod": "Go",
        "CMakeLists.txt": "C/C++", "Makefile": "Make",
    }
    stacks = sorted({lang for marker, lang in markers.items() if (ws / marker).exists()})
    lines = [f"Workspace: {ws}"]
    if info["is_git"]:
        dirty_txt = f" ({info['dirty']} alterado(s))" if info["dirty"] else " (limpo)"
        lines.append(f"Git: branch {info['branch']}{dirty_txt}")
    if stacks:
        lines.append(f"Stack: {', '.join(stacks)}")
    if entries:
        lines.append(f"Raiz: {', '.join(entries)}")
    return "\n".join(lines)
