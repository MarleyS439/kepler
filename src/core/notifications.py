"""
Notificações da área de trabalho com a identidade do Kepler.

Sem o nome do aplicativo e a indicação "desktop-entry", o Plasma não sabe quem notificou e mostra "notify-send"
com um ícone de documento vazio. Aqui toda notificação leva o nome, o ícone e o atalho (.desktop) do Kepler, e pode
ter botões: a escolha da pessoa chega numa função, numa thread à parte.
"""

import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional

from config import config

# Nome do atalho instalado (~/.local/share/applications/kepler.desktop): dá ao Plasma o nome e o ícone do app
DESKTOP_ENTRY = "kepler"
ICON_NAME = "kepler"
_ICON_FILE = Path(__file__).resolve().parents[2] / "assets" / "icons" / "themes" / "breeze" / "apps" / "48" / "kepler.png"
URGENCIES = ("low", "normal", "critical")


def _icon_installed() -> bool:
    data_dirs = [os.getenv("XDG_DATA_HOME") or str(Path.home() / ".local" / "share"),
                 *(os.getenv("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
    return any((Path(d) / "icons" / "hicolor" / "scalable" / "apps" / f"{ICON_NAME}.svg").is_file() for d in data_dirs if d)


def kepler_icon() -> str:
    """O ícone pelo nome, se instalado (o tema ajusta), ou o arquivo do projeto."""
    return ICON_NAME if _icon_installed() else str(_ICON_FILE)


def command(title: str, body: str = "", icon: str = "", urgency: str = "normal", category: str = "",
            timeout_ms: Optional[int] = None, actions: Optional[Dict[str, str]] = None, transient: bool = False) -> List[str]:
    """Linha de comando do notify-send com a identidade do Kepler."""
    args = ["notify-send", "--app-name", config.ASSISTANT_NAME, "--icon", icon or kepler_icon(),
            "--urgency", urgency if urgency in URGENCIES else "normal", "--hint", f"string:desktop-entry:{DESKTOP_ENTRY}"]
    if category:
        args += ["--category", category]
    if timeout_ms is not None:
        args += ["--expire-time", str(int(timeout_ms))]
    if transient:
        args.append("--transient")
    for name, label in (actions or {}).items():
        args += ["--action", f"{name}={label}"]
    # "--" impede que um título começando com "-" vire opção
    return [*args, "--", title or config.ASSISTANT_NAME, body]


def available() -> bool:
    return shutil.which("notify-send") is not None


def send(title: str, body: str = "", *, icon: str = "", urgency: str = "normal", category: str = "",
         timeout_ms: Optional[int] = None, actions: Optional[Dict[str, str]] = None,
         on_action: Optional[Callable[[str], None]] = None, transient: bool = False) -> bool:
    """
    Mostra uma notificação. Com 'actions' ({nome: rótulo}), aparecem botões, e o nome do escolhido vai para
    'on_action', chamada numa thread à parte quando a pessoa clica. Retorna False se não foi possível notificar.
    """
    if not available():
        return False
    args = command(title, body, icon, urgency, category, timeout_ms, actions, transient)
    try:
        if not actions:
            subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        # Com botões, o notify-send espera a escolha e a escreve na saída
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return False

    def wait() -> None:
        chosen = (process.communicate()[0] or "").strip()
        if chosen in (actions or {}) and on_action:
            try:
                on_action(chosen)
            except Exception:
                pass

    threading.Thread(target=wait, daemon=True, name="notificacao").start()
    return True
