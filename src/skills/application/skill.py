"""
Skill de Gerenciamento de Aplicativos do Sistema Operacional.

Permite que o assistente abra programas (ex: firefox, kate, dolphin, konsole),
encerre instâncias em execução e liste janelas/processos de usuários ativos.
"""

import os
import subprocess
import threading
from typing import Any, Dict, Set

from skills.application import running
from skills.application.desktop_entries import find_app
from skills.base import Skill
from skills.guardrails import audit_log, confirm_user_action


def _default_browser() -> str:
    """Nome do navegador padrão (xdg-settings), ex.: 'konstela' para konstela.desktop."""
    try:
        out = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.strip().removesuffix(".desktop")


class ApplicationsSkill(Skill):
    """
    Controlador de ciclo de vida de aplicativos desktop locais.
    """

    direct_actions = frozenset({"*"})

    # Último programa aberto por aqui, para "agora fecha" funcionar sem repetir o nome
    last_opened: str = ""

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'application'
        """
        return "application"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para abertura, encerramento e listagem de apps.
        """
        return "Gerencia aplicativos do sistema: abre ou fecha programas como navegador, editor de texto, terminal, arquivos, etc."

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('open', 'close', 'list') e application.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["open", "close", "list"],
                    "description": "Ação a ser executada: 'open' para abrir, 'close' para fechar ou 'list' para ver abertos.",
                },
                "application": {
                    "type": "string",
                    "description": "Nome do aplicativo, ex.: 'firefox', 'kate', 'dolphin'.",
                },
            },
            "required": ["action"],
        }

    PROTECTED_PROCESSES: Set[str] = {
        "systemd", "init", "plasmashell", "kwin_wayland", "kwin_x11",
        "dbus-daemon", "pipewire", "wireplumber", "xorg", "wayland",
        "python", "python3", "ollama", "sshd", "login", "sddm", "gdm",
        "konsole", "bash", "zsh", "fish", "zellij", "tmux",
    }

    # Mapeamento de apelidos comuns para os programas do KDE; sem eles, a busca usa o nome no menu do sistema
    APP_MAP: Dict[str, str] = {
        "navegador": "firefox",
        "browser": "firefox",
        "firefox": "firefox",
        "editor": "kate",
        "kate": "kate",
        "arquivos": "dolphin",
        "dolphin": "dolphin",
        "terminal": "konsole",
        "konsole": "konsole",
        "banco": "dbeaver",
        "dbeaver": "dbeaver",
        "calculadora": "kcalc",
        "calc": "kcalc",
    }

    def _close(self, app_name: str) -> str:
        wanted = app_name.lower().strip()
        if not wanted:
            return "Informe o nome do aplicativo que deseja fechar."
        wanted = self.APP_MAP.get(wanted, wanted)
        app = None if wanted in self.PROTECTED_PROCESSES else running.find_running(wanted)
        binary = app.process_name if app else wanted
        if binary in self.PROTECTED_PROCESSES:
            audit_log("application", "close", binary, "BLOCKED_PROTECTED")
            return f"🛡️ Bloqueio de Segurança: O processo '{binary}' é crítico para a sessão e não pode ser encerrado por aqui."
        if not app:
            known = find_app(wanted, fuzzy=False)
            if known and known.name == self.last_opened:
                self.last_opened = ""
            return f"{known.name if known else app_name} não está aberto."
        if not confirm_user_action("application:close", f"Fechar {app.name}. O que não estiver salvo pode se perder."):
            audit_log("application", "close", binary, "DENIED_BY_USER")
            return f"🛡️ Autorização Negada: {app.name} continua aberto."
        audit_log("application", "close", binary, "ALLOWED")
        if not running.close(app):
            return f"Pedi para {app.name} fechar, mas ele continua aberto. Veja se há algo para salvar na janela dele."
        if app.name == self.last_opened:
            self.last_opened = ""
        return f"{app.name} fechado."

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a ação solicitada sobre os aplicativos.

        Args:
            **kwargs: Dicionário contendo 'action' e opcionalmente 'application'.

        Returns:
            str: Mensagem de confirmação ou erro de execução.
        """
        action = kwargs.get("action", "open")
        app_name = kwargs.get("application", "")

        if action == "open":
            if not app_name:
                return "Informe o nome do aplicativo que deseja abrir."
            wanted = app_name.lower().strip()
            # "navegador" abre o navegador padrão do sistema (ex.: Konstela), não um nome fixo
            if wanted in ("navegador", "browser", "navegador padrão", "navegador web"):
                wanted = _default_browser() or wanted
            app = find_app(self.APP_MAP.get(wanted, wanted)) or find_app(wanted)
            if not app:
                return f"Não encontrei o aplicativo '{app_name}' entre os programas instalados."
            binary = app.name
            # Abrir um programa é ação de impacto: pode ser induzida por conteúdo não confiável (injeção de prompt)
            if not confirm_user_action("application:open", f"Abrir {binary}."):
                audit_log("application", "open", binary, "DENIED_BY_USER")
                return f"🛡️ Autorização Negada: o aplicativo '{binary}' não foi aberto."
            audit_log("application", "open", binary, "ALLOWED")
            try:
                process = subprocess.Popen(
                    app.command,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                # Sem alguém esperando por ele, o programa continuaria na lista de processos depois de fechado
                threading.Thread(target=process.wait, daemon=True).start()
                self.last_opened = binary
                return f"Abrindo {binary}."
            except FileNotFoundError:
                return f"Não foi possível encontrar o aplicativo '{binary}'. Verifique se está instalado."
            except Exception as e:
                return f"Erro ao abrir {binary}: {e}"

        elif action == "close":
            return self._close(app_name or self.last_opened)

        elif action == "list":
            try:
                # Lista processos gráficos comuns em execução pelo usuário atual
                user = os.environ.get("USER", "")
                cmd = ["pgrep", "-u", user, "-l"]
                ret = subprocess.run(cmd, capture_output=True, text=True)
                if ret.returncode == 0:
                    lines = ret.stdout.strip().split("\n")
                    known_open = set()
                    for line in lines:
                        parts = line.split(maxsplit=1)
                        if len(parts) == 2:
                            pname = parts[1].lower()
                            for alias, binary in self.APP_MAP.items():
                                if binary in pname:
                                    known_open.add(binary)
                    if known_open:
                        return f"Aplicativos conhecidos abertos: {', '.join(sorted(known_open))}."
                    return "Nenhum dos aplicativos monitorados está aberto no momento."
                return "Não foi possível listar os processos abertos."
            except Exception as e:
                return f"Erro ao listar aplicativos: {e}"

        return f"Ação '{action}' não reconhecida para aplicativos."
