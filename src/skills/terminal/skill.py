import os
import re
import subprocess
from datetime import datetime
from typing import Optional, Tuple
import psutil
from skills.base import Skill


class TerminalSkill(Skill):
    # Lista de padrões e comandos de alto risco bloqueados
    DANGEROUS_PATTERNS = [
        # Elevação de privilégios (nunca executar como root via IA)
        r"\b(sudo|doas|su)\b",
        # Exclusão destrutiva
        r"\brm\s+.*(-[a-zA-Z]*[rfRF]|--recursive|--force).*",
        r"\brm\s+(-[a-zA-Z]*\s+)?(\/|~|\*|\$HOME)\b",
        # Formatação e destruição de discos/partições
        r"\b(mkfs|fdisk|cfdisk|sfdisk|gdisk|parted|wipefs|cryptsetup)\b",
        r"\bdd\s+if=",
        # Escrita direta em dispositivos de bloco
        r">\s*/dev/(sd[a-z]|nvme[0-9]|vd[a-z]|loop[0-9])",
        # Desligamento / Reinicialização não supervisionados
        r"\b(shutdown|reboot|poweroff|halt|init\s+[06])\b",
        r"\bsystemctl\s+(poweroff|reboot|halt)\b",
        # Fork bombs
        r":\(\)\s*\{\s*:\|:&\s*\};:",
        # Execução arbitrária remota via pipe
        r"(curl|wget)\s+.*\|\s*(ba)?sh\b",
        # Alteração destrutiva de permissões raiz
        r"\bchmod\s+(-R\s+)?(777|000)\s+(\/|~|\$HOME)",
        r"\bchown\s+-R\s+.*(\/|~|\$HOME)",
    ]

    @property
    def name(self) -> str:
        return "terminal"

    @property
    def description(self) -> str:
        return "Consulta informações do sistema (data/hora, memória RAM, CPU, disco, bateria) e ajusta volume de áudio."

    @property
    def parameters(self) -> dict:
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

    def execute(self, **kwargs) -> str:
        action = kwargs.get("action", "status")

        if action == "datetime":
            now = datetime.now()
            dias = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
            dia_sem = dias[now.weekday()]
            return f"Hoje é {dia_sem}, {now.strftime('%d/%m/%Y')}, e agora são {now.strftime('%H horas e %M minutos')}."

        elif action == "status":
            ram = psutil.virtual_memory()
            disk = psutil.disk_usage("/")
            cpu = psutil.cpu_percent(interval=0.2)
            battery = psutil.sensors_battery()
            bat_str = f"{int(battery.percent)}%" if battery else "N/A"

            return (
                f"Status do Sistema:\n"
                f"- CPU: {cpu}% de uso\n"
                f"- Memória RAM: {ram.percent}% usada ({ram.used // (1024**2)} MB de {ram.total // (1024**2)} MB)\n"
                f"- Disco: {disk.percent}% usado ({disk.free // (1024**3)} GB livres)\n"
                f"- Bateria: {bat_str}"
            )

        elif action == "volume":
            vol_arg = kwargs.get("volume_param", "+5%")
            try:
                subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", vol_arg], capture_output=True)
                return f"Volume ajustado ({vol_arg})."
            except Exception:
                try:
                    subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", vol_arg], capture_output=True)
                    return f"Volume ajustado ({vol_arg})."
                except Exception as e:
                    return f"Erro ao ajustar volume: {e}"

        elif action == "exec":
            cmd = kwargs.get("command", "").strip()
            if not cmd:
                return "Nenhum comando fornecido."

            # Validação com Guardrails de Segurança
            is_dangerous, reason = self._is_dangerous_command(cmd)
            if is_dangerous:
                return f"🛡️ Bloqueio de Segurança: O comando foi rejeitado pelos guardrails do sistema ({reason})."

            try:
                res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=8)
                out = (res.stdout + res.stderr).strip()
                if len(out) > 1500:
                    out = out[:1500] + "... [saída truncada]"
                return out if out else "Comando executado com sucesso sem saída."
            except subprocess.TimeoutExpired:
                return f"🛡️ Limite de Tempo: O comando '{cmd}' excedeu o tempo máximo de 8 segundos e foi interrompido."
            except Exception as e:
                return f"Erro na execução do comando: {e}"

        return "Ação do terminal não reconhecida."

    def _is_dangerous_command(self, cmd: str) -> Tuple[bool, str]:
        cmd_clean = cmd.strip()
        for pattern in self.DANGEROUS_PATTERNS:
            if re.search(pattern, cmd_clean, re.IGNORECASE):
                return True, f"Padrão de risco detectado correspondente a: {pattern}"
        return False, ""
