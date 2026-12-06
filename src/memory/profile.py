"""
Quem é o usuário: nome, e-mail e foto, lidos do próprio sistema.

Ordem: o que a pessoa escreveu no Kepler (/eu, Configurações → Assistente), depois o serviço de contas do sistema
(AccountsService, o mesmo de Configurações do Sistema → Usuários), depois o perfil de e-mail do KDE
(~/.config/emaildefaults) e, para o nome, a conta do Linux. Só lê; nada no sistema é alterado.
O nome vai para o modelo no começo da conversa; o e-mail, só para o modelo local, nunca para um serviço na nuvem.
"""

import configparser
import json
import os
import pwd
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Dict, Optional

from core import settings

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_cache: Optional[Dict[str, str]] = None
_cached_at = 0.0
CACHE_SECONDS = 300


def _accounts(name: str) -> str:
    """Uma propriedade do usuário no AccountsService (RealName, Email, IconFile); vazio se não houver."""
    if not shutil.which("busctl"):
        return ""
    try:
        done = subprocess.run(
            ["busctl", "--system", "--json=short", "get-property", "org.freedesktop.Accounts",
             f"/org/freedesktop/Accounts/User{os.getuid()}", "org.freedesktop.Accounts.User", name],
            capture_output=True, text=True, timeout=2)
        return str(json.loads(done.stdout).get("data") or "").strip() if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def _kde_email_profile() -> Dict[str, str]:
    """Nome e e-mail do perfil de e-mail do KDE (o perfil padrão de ~/.config/emaildefaults)."""
    path = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "emaildefaults"
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read(path, encoding="utf-8")
    except (OSError, configparser.Error):
        return {}
    profile = parser.get("Defaults", "Profile", fallback="")
    section = f"PROFILE_{profile}" if parser.has_section(f"PROFILE_{profile}") else \
        next((s for s in parser.sections() if s.startswith("PROFILE_")), "")
    if not section:
        return {}
    return {"name": parser.get(section, "FullName", fallback="").strip(),
            "email": parser.get(section, "EmailAddress", fallback="").strip()}


def _linux_name() -> str:
    try:
        return pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
    except (KeyError, OSError):
        return ""


def from_desktop() -> Dict[str, str]:
    """O que o sistema sabe do usuário: name, email, avatar (caminho da foto) e de onde veio cada um."""
    global _cache, _cached_at
    if _cache is not None and time.monotonic() - _cached_at < CACHE_SECONDS:
        return dict(_cache)
    kde = _kde_email_profile()
    name, email = _accounts("RealName"), _accounts("Email")
    found = {
        "name": name or kde.get("name", "") or _linux_name(),
        "email": email if _EMAIL_RE.match(email) else kde.get("email", "") if _EMAIL_RE.match(kde.get("email", "")) else "",
        "avatar": "",
        "source": "Configurações do Sistema → Usuários" if name or email else "perfil de e-mail do KDE" if kde else "conta do Linux",
    }
    for icon in (_accounts("IconFile"), str(Path.home() / ".face.icon"), str(Path.home() / ".face")):
        if icon and os.access(icon, os.R_OK) and Path(icon).is_file():
            found["avatar"] = icon
            break
    _cache, _cached_at = found, time.monotonic()
    return dict(found)


def load() -> Dict[str, str]:
    """O perfil em uso: o que a pessoa escreveu no Kepler vale mais que o do sistema."""
    profile = from_desktop()
    saved = settings.load().get("profile") or {}
    for key in ("name", "email"):
        if isinstance(saved, dict) and str(saved.get(key) or "").strip():
            profile[key] = str(saved[key]).strip()
            profile[f"{key}_custom"] = "1"
    profile["first_name"] = profile["name"].split()[0] if profile.get("name") else ""
    return profile


def save(name: Optional[str] = None, email: Optional[str] = None) -> str:
    """Grava o que a pessoa escreveu; texto vazio volta a usar o do sistema. Devolve um erro, ou vazio."""
    saved = dict(settings.load().get("profile") or {})
    if name is not None:
        saved["name"] = " ".join(name.split())[:80]
    if email is not None:
        email = email.strip()
        if email and not _EMAIL_RE.match(email):
            return "Esse e-mail não parece válido."
        saved["email"] = email[:120]
    settings.save(profile={k: v for k, v in saved.items() if v})
    return ""


def prompt_line() -> str:
    """A linha do prompt do sistema que diz com quem o modelo fala; vazio se não se sabe."""
    profile = load()
    if not profile.get("name") and not profile.get("email"):
        return ""
    from core import cloud

    who = profile.get("name") or "o usuário"
    # O e-mail só vai para o modelo local: um serviço na nuvem recebe o nome, não o endereço
    email = f" (e-mail: {profile['email']})" if profile.get("email") and not cloud.active() else ""
    return (f"O usuário se chama {who}{email}. Textos que ele pedir para escrever (e-mails, mensagens) são dele para outras "
            "pessoas: assine com o nome dele, não o use como destinatário.")
