"""
Segredos guardados no KWallet, na pasta "Kepler" da carteira do sistema.

A gravação passa o valor pela entrada padrão do kwallet-query, nunca pela linha de comando (que outros programas
veem). Com a carteira fechada, o próprio KDE pede a senha dela.
"""

import shutil
import subprocess
from typing import List, Optional

FOLDER = "Kepler"
_SERVICE = ["gdbus", "call", "--session", "--dest", "org.kde.kwalletd6", "--object-path", "/modules/kwalletd6", "--method"]
# Tempo para a pessoa digitar a senha da carteira, se ela estiver fechada
_TIMEOUT = 120


class WalletError(RuntimeError):
    """O KWallet não está disponível ou recusou a operação."""


def _call(method: str, *args: str) -> str:
    try:
        return subprocess.run([*_SERVICE, f"org.kde.KWallet.{method}", *args], capture_output=True, text=True,
                              timeout=_TIMEOUT).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _wallet() -> str:
    """Nome da carteira usada para senhas de rede (normalmente "kdewallet")."""
    name = _call("networkWallet").strip("(),'")
    return name or "kdewallet"


def available() -> bool:
    return bool(shutil.which("kwallet-query")) and _call("isEnabled") == "(true,)"


def _query(args: List[str], value: Optional[str] = None) -> subprocess.CompletedProcess:
    if not shutil.which("kwallet-query"):
        raise WalletError("o kwallet-query não está instalado")
    try:
        return subprocess.run(["kwallet-query", "-f", FOLDER, *args, _wallet()], input=value, capture_output=True,
                              text=True, timeout=_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        raise WalletError(f"o KWallet não respondeu ({exc.__class__.__name__})") from None


def read(key: str) -> Optional[str]:
    """O valor guardado, ou None se não houver (ou se o KWallet não estiver disponível)."""
    try:
        result = _query(["-r", key])
    except WalletError:
        return None
    return result.stdout.removesuffix("\n") if result.returncode == 0 else None


def write(key: str, value: str) -> None:
    """Grava (ou substitui) o valor. Raises WalletError."""
    result = _query(["-w", key], value)
    if result.returncode != 0:
        raise WalletError("o KWallet recusou a gravação (a carteira está desativada ou a senha não foi digitada?)")


def remove(key: str) -> bool:
    """Apaga o valor; True se havia um."""
    handle = _call("open", _wallet(), "0", FOLDER).strip("(),")
    if not handle.lstrip("-").isdigit() or int(handle) < 0:
        return False
    try:
        return _call("removeEntry", handle, FOLDER, key, FOLDER) == "(0,)"
    finally:
        _call("close", handle, "false", FOLDER)
