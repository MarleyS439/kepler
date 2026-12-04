"""
Utilitários Compartilhados de Guardrails, Confirmação Interativa e Auditoria.

Centraliza a solicitação de autorização humana [s/N] para ações de impacto,
validação de URLs contra esquemas perigosos/SSRF e registro de auditoria local.
"""

from datetime import datetime
import ipaddress
import sys
import urllib.parse
from typing import Tuple

from config.paths import BASE_DIR

AUDIT_LOG_FILE = BASE_DIR / "audit.log"

_DANGEROUS_SCHEMES = ("file:", "javascript:", "data:", "vbscript:", "ftp:")
_BLOCKED_METADATA_HOSTS = {
    "169.254.169.254",
    "metadata.google.internal",
    "metadata.goog",
}


def confirm_user_action(action_label: str, detail: str) -> bool:
    """
    Solicita confirmação interativa [s/N] no terminal antes de executar uma ação de impacto.
    Em ambientes não interativos (sem TTY), nega por padrão por segurança.
    """
    if not sys.stdin or not sys.stdin.isatty():
        return False
    # A animação de atividade escreve na mesma linha da pergunta
    from ui.render import activity

    activity.stop()
    try:
        ans = (
            input(
                f"\n⚠️  Autorização necessária ({action_label}):\n"
                f"   {detail}\n"
                f"   Deseja autorizar a execução? [s/N]: "
            )
            .strip()
            .lower()
        )
        return ans in ("s", "sim", "y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def audit_log(skill: str, action: str, detail: str, status: str) -> None:
    """
    Registra eventos sensíveis/bloqueados em ~/.voice_assistant/audit.log.
    """
    try:
        BASE_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().isoformat(timespec="seconds")
        clean_detail = " ".join(str(detail).split())[:220]
        line = f"{ts} | {skill} | {action} | {status} | {clean_detail}\n"
        with open(AUDIT_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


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

    host = (parsed.hostname or "").lower()
    if not host:
        return False, "hostname ausente"

    if host in _BLOCKED_METADATA_HOSTS:
        return False, f"acesso a endpoint de metadados bloqueado ({host})"

    if not allow_local:
        if host in ("localhost", "0.0.0.0"):
            return False, f"acesso a host local bloqueado ({host})"
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_loopback or ip.is_link_local or ip.is_private or ip.is_unspecified:
                return False, f"acesso a IP privado/local bloqueado ({host})"
        except ValueError:
            pass

    return True, candidate
