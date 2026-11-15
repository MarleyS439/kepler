from datetime import datetime
import os
import psutil
import subprocess
from skills.base import Skill


class TerminalSkill(Skill):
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
            cmd = kwargs.get("command", "")
            if not cmd:
                return "Nenhum comando fornecido."
            try:
                res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
                out = (res.stdout + res.stderr).strip()
                return out[:1500] if out else "Comando executado com sucesso sem saída."
            except Exception as e:
                return f"Erro na execução do comando: {e}"

        return "Ação do terminal não reconhecida."
