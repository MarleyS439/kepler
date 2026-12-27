"""
Utilitários Compartilhados de Guardrails, Confirmação Interativa e Auditoria.

Centraliza a solicitação de autorização humana [s/N] para ações de impacto, a definição do que é
um arquivo privado, a validação de URLs contra SSRF e vazamento, e o registro de auditoria local.
"""

import ipaddress
import os
import re
import socket
import sys
import threading
import urllib.parse
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Deque, Iterable, List, Optional, Tuple

from config.paths import BASE_DIR

AUDIT_LOG_FILE = BASE_DIR / "audit.log"

# Níveis de permissão para ações de impacto:
# 0 = livre (somente leitura segura dentro dos workspaces permitidos)
# 1 = aprovável no Android autenticado (escrita/edição em workspace permitido, com diff/nonce/TTL)
# 2 = somente PC local (shell arbitrário, sudo, deleção, fora do workspace ou após conteúdo web não confiável)
LEVEL_FREE = 0
LEVEL_REMOTE_APPROVABLE = 1
LEVEL_LOCAL_ONLY = 2

_DANGEROUS_SCHEMES = ("file:", "javascript:", "data:", "vbscript:", "ftp:")
_BLOCKED_METADATA_HOSTS = {
    "169.254.169.254",
    "metadata.google.internal",
    "metadata.goog",
}

_taint_lock = threading.Lock()
_tainted_untrusted_web = False
_taint_source = ""


def reset_turn_taint() -> None:
    """Limpa a marcação de conteúdo web não confiável no início de um novo turno."""
    global _tainted_untrusted_web, _taint_source
    with _taint_lock:
        _tainted_untrusted_web = False
        _taint_source = ""


def mark_untrusted_web(source: str = "web") -> None:
    """Marca o turno atual como contaminado por conteúdo web externo."""
    global _tainted_untrusted_web, _taint_source
    with _taint_lock:
        _tainted_untrusted_web = True
        _taint_source = source or "web"


def is_turn_tainted() -> bool:
    """Indica se o turno atual já recebeu conteúdo de página web não confiável."""
    with _taint_lock:
        return _tainted_untrusted_web


def allowed_workspaces() -> List[Path]:
    """Pastas de trabalho permitidas para leitura/edição (configurável por KEPLER_ALLOWED_WORKSPACES)."""
    raw = os.getenv("KEPLER_ALLOWED_WORKSPACES", "").strip()
    if raw:
        items = [Path(p).expanduser() for p in raw.split(os.pathsep) if p.strip()]
    else:
        items = [Path.home() / "Projetos", Path.cwd()]
    resolved: List[Path] = []
    for item in items:
        try:
            r = item.resolve()
        except OSError:
            r = item
        if r not in resolved:
            resolved.append(r)
    return resolved


def is_in_allowed_workspace(path: Path) -> bool:
    """Indica se o caminho resolvido está dentro de algum workspace permitido."""
    try:
        candidate = (Path.home() / path.expanduser()).resolve()
    except OSError:
        return False
    return any(candidate == ws or candidate.is_relative_to(ws) for ws in allowed_workspaces())


def classify_permission_level(action_label: str, detail: str = "") -> int:
    """
    Classifica uma ação em Nível 0 (livre), 1 (aprovável no Android) ou 2 (somente PC local).
    Falha fechado: qualquer ação desconhecida, destrutiva ou contaminada por web exige PC local.
    """
    label = (action_label or "").strip().lower()
    low_detail = (detail or "").lower()

    # Taint tracking: qualquer escrita/execução após ler conteúdo web externo exige PC local
    if is_turn_tainted() and any(
        tok in label for tok in ("filesystem", "terminal", "document", "docker", "memory", "application", "desktop")
    ):
        return LEVEL_LOCAL_ONLY

    if any(tok in low_detail for tok in ("sudo", "rm -", "mkfs", "dd ", "chmod", "chown")):
        return LEVEL_LOCAL_ONLY

    if label.startswith(("terminal:", "docker:", "desktop:", "memory:clear", "application:close")):
        return LEVEL_LOCAL_ONLY

    if label.startswith(("filesystem:write", "filesystem:edit", "filesystem:append")):
        # Só é Nível 1 se o caminho alvo estiver explicitamente dentro de ALLOWED_WORKSPACES e não for privado
        match = re.search(r"([~/][^\s·]+)", detail)
        if match:
            target = Path(match.group(1))
            if is_in_allowed_workspace(target) and not is_private_path(target):
                return LEVEL_REMOTE_APPROVABLE
        return LEVEL_LOCAL_ONLY

    return LEVEL_LOCAL_ONLY


def confirm_user_action(
    action_label: str,
    detail: str,
    *,
    level: Optional[int] = None,
    diff_preview: str = "",
) -> bool:
    """
    Solicita confirmação interativa antes de executar uma ação de impacto: [s/N] no terminal ou um diálogo na janela.
    Em ambientes não interativos (sem TTY nem janela), nega por padrão por segurança.
    """
    from ui import events, prompt

    if not events.active() and (not sys.stdin or not sys.stdin.isatty()):
        return False

    # Caracteres de controle poderiam esconder na tela parte do que será executado
    visible = "".join(c if c.isprintable() else repr(c)[1:-1] for c in detail)
    effective_level = classify_permission_level(action_label, detail) if level is None else level
    if hasattr(prompt, "_source") and getattr(prompt._source, "confirm", None) is not None:
        try:
            return prompt.confirm(action_label, visible, level=effective_level, diff_preview=diff_preview)
        except TypeError:
            pass
    return prompt.confirm(action_label, visible)


def audit_log(skill: str, action: str, detail: str, status: str) -> None:
    """
    Registra eventos sensíveis/bloqueados em ~/.voice_assistant/audit.log.
    """
    try:
        BASE_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().isoformat(timespec="seconds")
        clean_detail = " ".join(str(detail).split())[:220]
        line = f"{ts} | {skill} | {action} | {status} | {clean_detail}\n"
        # O log registra comandos, URLs e prompts: nasce com permissão restrita ao dono (0600)
        fd = os.open(AUDIT_LOG_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


SENSITIVE_RE = re.compile(
    r"(?:^|/)\.env(?:\.[^/]*)?$|"
    r"\.(?:ssh|gnupg|env|aws|kube|netrc|pgpass|key|pem|p12|pfx|keystore|kdbx)\b|"
    r"shadow|sudoers|credential|secret|senha|password|passwd|token|keyring|wallet|auth\.log|"
    r"id_(?:rsa|dsa|ed25519|ecdsa)",
    re.IGNORECASE,
)

# Caminhos de sistema que podem conter segredos/configuração sensível (confirmação exigida, não auto-leitura)
_SENSITIVE_SYSTEM_PATHS = ("/etc", "/var/log", "/boot", "/root")


def is_private_path(path: Path) -> bool:
    """
    Indica se o caminho pode guardar segredos ou configuração: itens ocultos (~/.config, ~/.bash_history...),
    nomes sensíveis e dados de processos em /proc. Links simbólicos são seguidos antes da análise.
    """
    absolute = Path.home() / path.expanduser()
    for candidate in (absolute, absolute.resolve()):
        parts = candidate.parts
        # As capturas, rascunhos e conversas do próprio assistente ficam em uma pasta oculta
        for folder in ("scratch", "screenshots", "conversas"):
            if candidate.is_relative_to(BASE_DIR / folder):
                parts = candidate.relative_to(BASE_DIR / folder).parts
        if any(p.startswith(".") and p != ".." for p in parts) or SENSITIVE_RE.search("/".join(parts)):
            return True
        if len(parts) > 2 and parts[1] == "proc" and (parts[2].isdigit() or parts[2].endswith("self")):
            return True
        posix = candidate.as_posix()
        if any(posix == base or posix.startswith(base + "/") for base in _SENSITIVE_SYSTEM_PATHS):
            return True
    return False


# Últimas mensagens do usuário: uma URL só é aberta sem perguntar se ele a escreveu ou se veio de uma busca
_user_texts: Deque[str] = deque(maxlen=20)
_found_urls: Deque[str] = deque(maxlen=200)


def note_user_text(text: str) -> None:
    """Registra o que o usuário escreveu ou falou."""
    _user_texts.append(text.lower())


def note_found_urls(urls: Iterable[str]) -> None:
    """Registra endereços devolvidos por um buscador."""
    _found_urls.extend(_url_key(url) for url in urls)


def forget_session() -> None:
    """Esquece as mensagens e os endereços da conversa excluída."""
    _user_texts.clear()
    _found_urls.clear()


def _url_key(url: str) -> str:
    return re.sub(r"^https?://", "", url.strip()).rstrip("/")


def is_expected_url(url: str) -> bool:
    """
    Indica se a URL tem origem conhecida. As demais foram montadas pelo modelo, talvez induzido por uma
    página, e poderiam levar dados do usuário no endereço.
    """
    key = _url_key(url)
    if key in _found_urls:
        return True
    typed = {_url_key(word.strip("\"'<>(),;!?.")) for text in _user_texts for word in text.split()}
    if key.lower() in typed or key.lower().removeprefix("www.") in typed:
        return True
    # "abra o youtube": só a página inicial, de um domínio cujo nome o usuário disse
    site = re.fullmatch(r"(?:www\.)?([a-z0-9-]{2,})\.(?:com|org|net|gov|edu|io|dev)(?:\.br)?", key.lower())
    return bool(site) and any(site[1] in re.findall(r"[\w-]+", text) for text in _user_texts)


def resolve_public_host(host: str) -> List[str]:
    """
    Resolve um nome e devolve os seus IPs, todos públicos.

    Raises:
        ValueError: Nome inexistente, ou que aponta (ainda que em parte) para a rede local.
    """
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise ValueError(f"domínio não encontrado ({host})") from None
    addresses = [item[4][0].split("%")[0] for item in found]
    for address in addresses:
        ip = ipaddress.ip_address(address)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise ValueError(f"acesso a IP privado/local bloqueado ({host})")
    return addresses


def is_safe_url(url: str, allow_local: bool = False) -> Tuple[bool, str]:
    """
    Valida se a URL usa esquema http/https seguro e não aponta para endpoints internos/metadata.
    """
    raw = (url or "").strip()
    if not raw:
        return False, "URL vazia"

    lower_raw = raw.lower()
    if any(lower_raw.startswith(s) for s in _DANGEROUS_SCHEMES):
        return False, f"esquema não permitido ({raw.split(':', 1)[0]})"

    candidate = raw if lower_raw.startswith(("http://", "https://")) else f"https://{raw}"
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False, "URL inválida ou sem domínio"
    if parsed.username or parsed.password:
        return False, "URL com credenciais embutidas não permitida"

    host = (parsed.hostname or "").lower()
    if not host:
        return False, "hostname ausente"

    if host in _BLOCKED_METADATA_HOSTS:
        return False, f"acesso a endpoint de metadados bloqueado ({host})"

    if not allow_local:
        try:
            resolve_public_host(host)
        except ValueError as exc:
            return False, str(exc)

    return True, candidate
