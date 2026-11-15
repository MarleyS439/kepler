"""
Skill de Sistema e Terminal Seguro.

Permite consulta de telemetria do computador (CPU, RAM, disco, bateria, data e hora)
e ajuste de volume de áudio via PipeWire/ALSA. Inclui guardrails rigorosos de segurança
com blocklist de comandos destrutivos (sudo, rm -rf, mkfs, dd, fork bombs, etc.).
"""

import os
import re
import subprocess
from datetime import datetime
from typing import Any, List, Optional, Tuple
import psutil
from skills.base import Skill


class TerminalSkill(Skill):
    """
    Controlador de telemetria do sistema operacional e execução segura de comandos de terminal.
    """

    # Lista de padrões e comandos de alto risco bloqueados por segurança
    DANGEROUS_PATTERNS: List[str] = [
        r"\b(sudo|doas|su)\b",
        r"\brm\s+.*(-[a-zA-Z]*[rfRF]|--recursive|--force).*",
        r"\brm\s+(-[a-zA-Z]*\s+)?(\/|~|\*|\$HOME)\b",
        r"\b(mkfs|fdisk|cfdisk|sfdisk|gdisk|parted|wipefs|cryptsetup)\b",
        r"\bdd\s+if=",
        r">\s*/dev/(sd[a-z]|nvme[0-9]|vd[a-z]|loop[0-9])",
        r"\b(shutdown|reboot|poweroff|halt|init\s+[06])\b",
        r"\bsystemctl\s+(poweroff|reboot|halt)\b",
        r":\(\)\s*\{\s*:\|:&\s*\};:",
        r"(curl|wget)\s+.*\|\s*(ba)?sh\b",
        r"\bchmod\s+(-R\s+)?(777|000)\s+(\/|~|\$HOME)",
        r"\bchown\s+-R\s+.*(\/|~|\$HOME)",
    ]

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'terminal'
        """
        return "terminal"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para status, data/hora e volume.
        """
        return "Consulta informações do sistema (data/hora, memória RAM, CPU, disco, bateria) e ajusta volume de áudio."

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Parâmetros suportados (action, volume_param, command).
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["status", "datetime", "volume", "exec"],
                    "description": "'status' (estatísticas do pc), 'datetime' (data e hora), 'volume' (ajustar/consultar volume) ou 'exec'.",
                },
                "volume_param": {
                    "type": "string",
                    "description": "Parâmetro de volume (ex: '+5%', '-5%', 'toggle', '50%').",
                },
                "command": {
                    "type": "string",
                    "description": "Comando de shell a executar quando a ação for 'exec'.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a ação solicitada sobre o sistema ou volume.

        Args:
            **kwargs: Dicionário contendo 'action', 'volume_param' ou 'command'.

        Returns:
            str: Resumo das estatísticas, hora atual ou confirmação do ajuste de volume.
        """
        action = kwargs.get("action", "status")

        if action == "datetime":
            agora = datetime.now()
            dias = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
            dia_sem = dias[agora.weekday()]
            return f"Hoje é {dia_sem}, {agora.strftime('%d/%m/%Y')} e agora são {agora.strftime('%H:%M')}."

        elif action == "status":
            cpu = psutil.cpu_percent(interval=0.5)
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("/")
            battery = psutil.sensors_battery()

            res = (
                f"Status do PC: CPU em {cpu:.1f}%, Memória RAM usada: {mem.used / (1024**3):.1f} GB de "
                f"{mem.total / (1024**3):.1f} GB ({mem.percent}%), Disco livre: {disk.free / (1024**3):.1f} GB "
                f"de {disk.total / (1024**3):.1f} GB."
            )
            if battery:
                status_bateria = "carregando" if battery.power_plugged else "na bateria"
                res += f" Bateria: {battery.percent:.0f}% ({status_bateria})."
            return res

        elif action == "volume":
            param = kwargs.get("volume_param")
            if param:
                try:
                    subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", param], check=True)
                    return f"Volume ajustado com: {param}."
                except Exception:
                    pass
                try:
                    subprocess.run(["amixer", "-D", "pulse", "sset", "Master", param], check=True)
                    return f"Volume ajustado para: {param}."
                except Exception as e:
                    return f"Não foi possível ajustar o volume: {e}"
            else:
                try:
                    out = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True)
                    if out.returncode == 0:
                        return f"Status do volume: {out.stdout.strip()}."
                except Exception:
                    pass
                return "Volume atual não pôde ser determinado."

        elif action == "exec":
            cmd = kwargs.get("command", "")
            if not cmd:
                return "Erro: Nenhum comando informado para execução."

            safe, reason = self._is_safe_command(cmd)
            if not safe:
                return f"🛡️ Bloqueio de Segurança: O comando '{cmd}' foi impedido ({reason})."

            try:
                proc = subprocess.run(
                    cmd,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=8.0,
                    cwd=str(os.path.expanduser("~")),
                )
                output = proc.stdout.strip() or proc.stderr.strip()
                if len(output) > 1000:
                    output = output[:1000] + "... [saída truncada]"
                return f"Retorno do comando (código {proc.returncode}):\n{output}"
            except subprocess.TimeoutExpired:
                return f"Tempo limite esgotado (8s) na execução de: {cmd}"
            except Exception as e:
                return f"Erro ao executar comando: {e}"

        return "Ação do terminal não reconhecida."

    def _is_safe_command(self, cmd: str) -> Tuple[bool, str]:
        """
        Valida o comando contra a lista de expressões perigosas e padrões destrutivos.

        Args:
            cmd: Linha de comando a ser inspecionada.

        Returns:
            Tuple[bool, str]: (Comando seguro?, Motivo da rejeição se inseguro).
        """
        for pattern in self.DANGEROUS_PATTERNS:
            if re.search(pattern, cmd, re.IGNORECASE):
                return False, f"detectado padrão perigoso ou comando de alto risco: {pattern}"
        return True, ""
