"""
Skill de Gerenciamento e Monitoramento de Containers Docker.

Permite consultar containers ativos e parados, inspecionar consumo de CPU e RAM
em tempo real (stats) e iniciar, pausar ou reiniciar containers de desenvolvimento
através do utilitário nativo da CLI do Docker.
"""

import shutil
import subprocess
from typing import Any
from skills.base import Skill
from skills.guardrails import audit_log, confirm_user_action


class DockerSkill(Skill):
    """
    Controlador de containers locais Docker.
    """

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'docker'
        """
        return "docker"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para gerenciar e monitorar containers Docker.
        """
        return (
            "Gerencia e monitora containers Docker no Linux: 'ps'/'list' para listar containers (ativos e parados), "
            "'stats' para verificar consumo de CPU e memória RAM dos containers, e 'start', 'stop' ou 'restart' para controlar instâncias."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('ps', 'stats', 'start', 'stop', 'restart') e container opcional.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["ps", "list", "stats", "start", "stop", "restart"],
                    "description": "Ação: 'ps' ou 'list' para listar containers, 'stats' para recursos, 'start' para iniciar, 'stop' para parar ou 'restart' para reiniciar.",
                },
                "container": {
                    "type": "string",
                    "description": "Nome ou ID do container alvo quando a ação for 'start', 'stop' ou 'restart'.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa operações com containers Docker.

        Args:
            **kwargs: Dicionário contendo 'action' e 'container'.

        Returns:
            str: Tabela textual com status, consumo de recursos ou confirmação da ação.
        """
        if not shutil.which("docker"):
            return "Erro: O comando 'docker' não está instalado no sistema operacional."

        action = kwargs.get("action", "ps").lower()
        container = kwargs.get("container", "").strip()

        if action in ("ps", "list"):
            return self._list_containers()

        elif action == "stats":
            return self._container_stats()

        elif action in ("start", "stop", "restart"):
            if not container:
                return f"Erro: Especifique o nome ou ID do container para executar '{action}'."
            return self._control_container(action, container)

        return f"Ação Docker '{action}' não reconhecida. Use 'ps', 'stats', 'start', 'stop' ou 'restart'."

    def _list_containers(self) -> str:
        """Lista todos os containers ativos e parados."""
        try:
            cmd = [
                "docker", "ps", "-a",
                "--format", "table {{.Names}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}"
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode != 0:
                err = res.stderr.strip()
                if "permission denied" in err.lower() or "connect" in err.lower():
                    return "Aviso: O daemon do Docker não está em execução ou o usuário não pertence ao grupo 'docker'."
                return f"Erro ao listar containers: {err}"

            out = res.stdout.strip()
            if not out or out.count("\n") == 0:
                return "Nenhum container Docker encontrado no sistema."
            return f"🐳 Containers Docker:\n{out}"
        except Exception as e:
            return f"Erro ao consultar Docker: {e}"

    def _container_stats(self) -> str:
        """Coleta métricas instantâneas de uso de CPU e RAM dos containers em execução."""
        try:
            cmd = [
                "docker", "stats", "--no-stream",
                "--format", "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.NetIO}}"
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode != 0:
                return f"Erro ao coletar estatísticas do Docker: {res.stderr.strip()}"

            out = res.stdout.strip()
            if not out or out.count("\n") == 0:
                return "Nenhum container Docker ativo no momento para coletar métricas."
            return f"📊 Consumo de Recursos por Container:\n{out}"
        except Exception as e:
            return f"Erro ao coletar stats do Docker: {e}"

    def _control_container(self, action: str, container: str) -> str:
        """Inicia, para ou reinicia um container específico."""
        if action in ("stop", "restart"):
            if not confirm_user_action(f"docker:{action}", f"Container '{container}'"):
                audit_log("docker", action, container, "DENIED_BY_USER")
                return f"🛡️ Autorização Negada: A ação '{action}' no container '{container}' foi cancelada."
        audit_log("docker", action, container, "ALLOWED")
        try:
            # '--' impede que um nome de container iniciado por '-' vire opção do docker
            cmd = ["docker", action, "--", container]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if res.returncode == 0:
                action_past = "iniciado" if action == "start" else "pausado/parado" if action == "stop" else "reiniciado"
                return f"🐳 Container '{container}' {action_past} com sucesso!"
            return f"Falha ao executar '{action}' no container '{container}': {res.stderr.strip()}"
        except Exception as e:
            return f"Erro ao controlar container '{container}': {e}"
