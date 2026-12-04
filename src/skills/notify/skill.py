"""
Skill de Notificações de Desktop para Linux (KDE, GNOME, Hyprland).

Envia alertas visuais na bandeja do sistema operacional utilizando o utilitário nativo
'notify-send' do freedesktop, permitindo avisar o usuário mesmo quando o terminal não estiver focado.
"""

import shutil
import subprocess
from typing import Any
from config import config
from skills.base import Skill


class NotifySkill(Skill):
    """
    Controlador de notificações visuais na área de trabalho.
    """

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'notify'
        """
        return "notify"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para envio de notificações gráficas.
        """
        return (
            "Envia notificações gráficas para a área de trabalho do Linux (notify-send). "
            "Use para exibir lembretes visuais ou alertas na tela enquanto o usuário trabalha em outros apps."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com title, message e urgency.
        """
        return {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Título da notificação (ex: 'Lembrete do Jarvis', 'Tarefa Concluída').",
                },
                "message": {
                    "type": "string",
                    "description": "Corpo da mensagem a ser exibida na notificação.",
                },
                "urgency": {
                    "type": "string",
                    "enum": ["low", "normal", "critical"],
                    "description": "Nível de urgência da notificação. Padrão: 'normal'.",
                },
            },
            "required": ["message"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Dispara a notificação de desktop via notify-send.

        Args:
            **kwargs: Dicionário contendo 'title', 'message' e 'urgency'.

        Returns:
            str: Confirmação do disparo da notificação.
        """
        if not shutil.which("notify-send"):
            return "Erro: O utilitário 'notify-send' não está disponível no sistema."

        title = kwargs.get("title") or config.ASSISTANT_NAME
        message = kwargs.get("message") or ""
        urgency = kwargs.get("urgency", "normal").lower()

        if not message:
            return "Nenhuma mensagem informada para a notificação."

        cmd = [
            "notify-send",
            title,
            message,
            "-u", urgency,
            "-i", "dialog-information",
            "-a", config.ASSISTANT_NAME,
        ]

        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return f"🔔 Notificação enviada para a tela: '{title}: {message}'"
        except Exception as e:
            return f"Erro ao disparar notificação: {e}"
