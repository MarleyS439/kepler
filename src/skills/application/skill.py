import os
import subprocess
from skills.base import Skill


class ApplicationsSkill(Skill):
    @property
    def name(self) -> str:
        return "application"

    @property
    def description(self) -> str:
        return "Gerencia aplicativos do sistema: abre ou fecha programas como navegador, editor de texto, terminal, arquivos, etc."

    @property
    def parameters(self) -> dict:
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
                    "description": "Nome do aplicativo (ex: 'firefox', 'kate', 'dolphin', 'konsole', 'dbeaver', 'code', 'calc').",
                },
            },
            "required": ["action"],
        }

    APP_MAP = {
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

    def execute(self, **kwargs) -> str:
        action = kwargs.get("action", "open")
        app_name = kwargs.get("application", "").lower().strip()

        target_cmd = self.APP_MAP.get(app_name, app_name)

        if action == "open":
            if not target_cmd:
                return "Informe qual aplicativo deseja abrir."
            try:
                subprocess.Popen([target_cmd], start_new_session=True)
                return f"Aplicativo {app_name} iniciado com sucesso."
            except FileNotFoundError:
                return f"Aplicativo '{app_name}' não encontrado no sistema."
            except Exception as e:
                return f"Erro ao abrir {app_name}: {e}"

        elif action == "close":
            if not target_cmd:
                return "Informe qual aplicativo deseja fechar."
            try:
                res = subprocess.run(["pkill", "-f", target_cmd], capture_output=True)
                if res.returncode == 0:
                    return f"Aplicativo {app_name} finalizado."
                return f"Nenhum processo em execução encontrado para {app_name}."
            except Exception as e:
                return f"Erro ao fechar {app_name}: {e}"

        elif action == "list":
            running = []
            for known, cmd in set(self.APP_MAP.items()):
                check = subprocess.run(["pgrep", "-f", cmd], capture_output=True)
                if check.returncode == 0:
                    running.append(cmd)
            running = sorted(list(set(running)))
            if running:
                return f"Aplicativos principais em execução: {', '.join(running)}"
            return "Nenhum aplicativo principal detectado em execução."

        return "Ação não suportada."
