"""
Índice dos aplicativos instalados, lido dos arquivos .desktop do sistema.

Permite abrir um programa pelo nome que aparece no menu ("Visual Studio Code", "calculadora")
sem depender de uma lista fixa de binários.
"""

import configparser
import difflib
import os
import re
import shlex
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional

from actions.intent_router import normalize_input
from config import config

# Abre um comando no terminal que o usuário tiver instalado
_OPEN_TERMINAL = config.BASE_DIR / "scripts" / "open-terminal.sh"


class DesktopApp(NamedTuple):
    """Aplicativo instalado: nome exibido no menu e comando de execução."""

    name: str
    command: List[str]


def _application_dirs() -> List[Path]:
    data_home = os.getenv("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    data_dirs = os.getenv("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    roots = [data_home, *data_dirs.split(":"), "/var/lib/flatpak/exports/share"]
    return [Path(root) / "applications" for root in dict.fromkeys(roots) if root]


@lru_cache(maxsize=1)
def installed_apps() -> Dict[str, DesktopApp]:
    """Mapeia nomes normalizados (nome, nome em português e binário) para cada aplicativo visível."""
    apps: Dict[str, DesktopApp] = {}
    for directory in _application_dirs():
        for file in sorted(directory.glob("*.desktop")):
            parser = configparser.RawConfigParser(strict=False)
            parser.optionxform = str
            try:
                parser.read(file, encoding="utf-8")
                entry = parser["Desktop Entry"]
                if entry.get("Type") != "Application" or entry.get("NoDisplay", "").lower() == "true":
                    continue
                # Códigos %f, %U... são marcadores para arquivos, dispensáveis ao abrir o app vazio
                command = [arg for arg in shlex.split(entry["Exec"]) if not re.fullmatch(r"%[a-zA-Z]", arg)]
            except (configparser.Error, KeyError, ValueError, OSError):
                continue
            if not command:
                continue
            if entry.get("Terminal", "").lower() == "true":
                command = [str(_OPEN_TERMINAL), *command]
            app = DesktopApp(entry.get("Name[pt_BR]") or entry.get("Name") or file.stem, command)
            for alias in (entry.get("Name"), entry.get("Name[pt_BR]"), file.stem, Path(command[0]).name):
                if alias:
                    apps.setdefault(normalize_input(alias), app)
    return apps


def find_app(query: str, fuzzy: bool = True) -> Optional[DesktopApp]:
    """Localiza um aplicativo pelo nome: exato, depois por palavra inteira e por fim aproximado."""
    wanted = normalize_input(query)
    apps = installed_apps()
    if not wanted:
        return None
    if wanted in apps:
        return apps[wanted]
    if not fuzzy:
        return None
    partial = [name for name in apps if re.search(rf"\b{re.escape(wanted)}\b", name)]
    if partial:
        return apps[min(partial, key=len)]
    close = difflib.get_close_matches(wanted, apps, n=1, cutoff=0.8)
    return apps[close[0]] if close else None
