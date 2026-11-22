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
from skills.guardrails import audit_log, confirm_user_action


class TerminalSkill(Skill):
    """
    Controlador de telemetria do sistema operacional e execução segura de comandos de terminal.
    """

    # Lista de padrões e comandos de alto risco bloqueados por segurança (nunca permitidos)
    DANGEROUS_PATTERNS: List[str] = [
        r"\b(sudo|doas|su)\b",
        r"(?:^|[\s;|&`/\\])r['\"]?m\s+.*(-[a-zA-Z]*[rfRF]|--recursive|--force)",
        r"(?:^|[\s;|&`/\\])r['\"]?m\s+(?:-[a-zA-Z]+\s+)*(?:\.{1,2}(?:/\*?)?|/|~|\*|\$HOME|\$\{HOME\})(?:\s|$|[;|&])",
        r"\bfind\b.*(?:-delete|-exec\s+(?:/\S*/)?rm\b)",
        r"\bxargs\s+(?:/\S*/)?rm\b",
        r"\b(shutil\.rmtree|os\.remove|os\.unlink)\b",
        r"\b(mkfs|fdisk|cfdisk|sfdisk|gdisk|parted|wipefs|cryptsetup)\b",
        r"\bdd\s+if=",
        r">\s*/dev/(sd[a-z]|nvme[0-9]|vd[a-z]|loop[0-9])",
        r"\b(shutdown|reboot|poweroff|halt|init\s+[06])\b",
        r"\bsystemctl\s+(poweroff|reboot|halt)\b",
        r":\(\)\s*\{\s*:\|:&\s*\};:",
        r"(curl|wget)\s+.*\|\s*(ba)?sh\b",
        r"\bchmod\s+(-R\s+)?(777|000)\s+(?:/|~|\$HOME|\.)",
        r"\bchown\s+-R\s+.*(?:/|~|\$HOME|\.)",
    ]

    # Padrões potencialmente destrutivos que exigem autorização explícita do usuário [s/N]
    CONFIRM_PATTERNS: List[str] = [
        r"(?:^|[\s;|&`/\\])(rm|rmdir|unlink|shred)\b",
        r"\btruncate\b",
        r"\bgit\s+(?:reset\s+--hard|clean\s+-[a-zA-Z]*f)",
        r"\bmv\s+.*\s+/dev/null\b",
        r"\b(ba)?sh\s+-c\b",
        r"\beval\s+",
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
            str: Resumo funcional para diagnóstico, processos, serviços systemd, telemetria e volume.
        """
        return (
            "Diagnostica o computador no Linux (Arch/CachyOS): verifica uso de RAM, CPU, disco e bateria ('status'), "
            "faz diagnóstico completo ('diagnose'), lista os processos que mais consomem memória e CPU ('processes'), "
            "verifica o estado de serviços do sistema como mariadb, docker, ollama ('service') via systemctl, "
            "consulta data/hora ('datetime') e ajusta volume de áudio ('volume')."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Parâmetros suportados (action, service_name, volume_param, command).
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["status", "diagnose", "processes", "service", "datetime", "volume", "exec"],
                    "description": (
                        "Ação: 'diagnose' (diagnóstico completo do PC), 'processes' (quais apps consomem mais RAM e CPU), "
                        "'service' (verifica se um serviço systemd está ativo, ex: mariadb, docker, ollama), "
                        "'status' (telemetria rápida), 'datetime' (data/hora), 'volume' (áudio) ou 'exec' (shell seguro)."
                    ),
                },
                "service_name": {
                    "type": "string",
                    "description": "Nome do serviço systemd para consultar com action='service' (ex: 'mariadb', 'docker', 'ollama', 'bluetooth').",
                },
                "volume_param": {
                    "type": "string",
                    "description": "Parâmetro de volume (ex: '+5%', '-5%', 'toggle', '50%').",
                },
                "command": {
                    "type": "string",
                    "description": "Comando de shell seguro a executar quando a ação for 'exec'.",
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

        elif action == "processes":
            # Coleta processos e ordena pelos maiores consumidores de RAM e CPU
            procs = []
            for p in psutil.process_iter(['pid', 'name', 'memory_percent', 'cpu_percent', 'memory_info']):
                try:
                    info = p.info
                    rss_mb = (info.get('memory_info').rss // (1024 * 1024)) if info.get('memory_info') else 0
                    procs.append({
                        'pid': info.get('pid'),
                        'name': info.get('name'),
                        'ram_mb': rss_mb,
                        'ram_pct': round(info.get('memory_percent') or 0, 1),
                        'cpu_pct': round(info.get('cpu_percent') or 0, 1),
                    })
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass

            top_ram = sorted(procs, key=lambda x: x['ram_mb'], reverse=True)[:5]
            top_cpu = sorted(procs, key=lambda x: x['cpu_pct'], reverse=True)[:5]

            lines = ["🔍 Processos com Maior Consumo no Sistema:"]
            lines.append("\n📈 Top 5 Consumidores de Memória RAM:")
            for p in top_ram:
                lines.append(f"  • {p['name']} (PID {p['pid']}): {p['ram_mb']} MB ({p['ram_pct']}% da RAM)")

            lines.append("\n⚡ Top 5 Consumidores de CPU:")
            for p in top_cpu:
                lines.append(f"  • {p['name']} (PID {p['pid']}): {p['cpu_pct']}% CPU")

            return "\n".join(lines)

        elif action == "service":
            svc = kwargs.get("service_name") or kwargs.get("command") or ""
            svc = svc.strip().replace("service ", "").replace("systemctl ", "").replace("status ", "").replace(".service", "")
            if not svc:
                return "Erro: Especifique o nome do serviço a ser verificado (ex: 'mariadb', 'docker', 'ollama')."

            try:
                # Verifica status oficial via systemd no Arch/CachyOS
                check_active = subprocess.run(["systemctl", "is-active", svc], capture_output=True, text=True)
                is_active = check_active.stdout.strip()

                status_cmd = subprocess.run(["systemctl", "status", svc, "--lines=4", "--no-pager"], capture_output=True, text=True)
                summary = status_cmd.stdout.strip() or status_cmd.stderr.strip()

                state_desc = "🟢 EM EXECUÇÃO (Ativo)" if is_active == "active" else f"🔴 PARADO ou INATIVO ({is_active})"
                return (
                    f"Status do Serviço '{svc}' no Linux (systemd):\n"
                    f"• Estado: {state_desc}\n"
                    f"• Detalhes do serviço:\n{summary}"
                )
            except Exception as e:
                return f"Erro ao consultar serviço '{svc}': {e}"

        elif action == "diagnose":
            cpu = psutil.cpu_percent(interval=0.5)
            mem = psutil.virtual_memory()
            swap = psutil.swap_memory()
            disk_root = psutil.disk_usage("/")
            battery = psutil.sensors_battery()
            boot_time = datetime.fromtimestamp(psutil.boot_time()).strftime("%d/%m/%Y às %H:%M:%S")

            lines = [
                "🩺 Diagnóstico Geral do Computador (CachyOS/Linux):",
                f"• Processador (CPU): {cpu:.1f}% de uso em 8 threads",
                f"• Memória RAM: {mem.used / (1024**3):.1f} GB usados de {mem.total / (1024**3):.1f} GB ({mem.percent}%) [Disponível: {mem.available / (1024**3):.1f} GB]",
                f"• Memória Swap: {swap.used / (1024**3):.1f} GB de {swap.total / (1024**3):.1f} GB ({swap.percent}%)",
                f"• Disco Raiz (/): {disk_root.free / (1024**3):.1f} GB livres de {disk_root.total / (1024**3):.1f} GB ({disk_root.percent}% ocupado)",
                f"• Sistema Ligado desde: {boot_time}",
            ]
            if battery:
                status_bateria = "carregando na tomada" if battery.power_plugged else "operando na bateria"
                lines.append(f"• Bateria: {battery.percent:.0f}% ({status_bateria})")

            # Adiciona os 3 maiores consumidores de RAM
            try:
                procs = []
                for p in psutil.process_iter(['name', 'memory_info']):
                    try:
                        procs.append((p.info['name'], p.info['memory_info'].rss // (1024 * 1024)))
                    except Exception:
                        pass
                procs.sort(key=lambda x: x[1], reverse=True)
                top_3 = [f"{name} ({mb} MB)" for name, mb in procs[:3]]
                lines.append(f"• Maiores consumidores de RAM agora: {', '.join(top_3)}")
            except Exception:
                pass

            return "\n".join(lines)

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
                audit_log("terminal", "exec", cmd, f"BLOCKED: {reason}")
                return f"🛡️ Bloqueio de Segurança: O comando '{cmd}' foi impedido ({reason})."

            if self._requires_confirmation(cmd) and not self._confirm_destructive_command(cmd):
                audit_log("terminal", "exec", cmd, "DENIED_BY_USER")
                return f"🛡️ Autorização Negada: O comando destrutivo '{cmd}' exige confirmação explícita do usuário e foi cancelado."

            audit_log("terminal", "exec", cmd, "ALLOWED")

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

    def _requires_confirmation(self, cmd: str) -> bool:
        """
        Verifica se o comando realiza exclusão/modificação destrutiva e exige autorização explícita.
        """
        for pattern in self.CONFIRM_PATTERNS:
            if re.search(pattern, cmd, re.IGNORECASE):
                return True
        return False

    def _confirm_destructive_command(self, cmd: str) -> bool:
        """
        Solicita confirmação interativa [s/N] no terminal antes de executar comando destrutivo.
        Em ambientes não interativos, nega por padrão.
        """
        return confirm_user_action("terminal:exec", cmd)
