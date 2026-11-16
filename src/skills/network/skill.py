"""
Skill de Diagnóstico de Rede e Conectividade para Linux (Arch/CachyOS).

Permite consultar endereços IP (local e público), medir latência em tempo real (ping)
e verificar a rede Wi-Fi conectada através de utilitários nativos (ip, ping, nmcli).
"""

import re
import shutil
import socket
import subprocess
from typing import Any, Optional
import requests
from skills.base import Skill


class NetworkSkill(Skill):
    """
    Controlador de diagnóstico e informações de rede.
    """

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'network'
        """
        return "network"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para diagnóstico de IP, Wi-Fi e latência de rede.
        """
        return (
            "Diagnostica conexões de rede e internet: consulta endereço IP (local e público), "
            "testa latência de conexão (ping) e verifica a rede Wi-Fi conectada. "
            "Ações: 'info' (IPs e status geral), 'ping' (teste de latência) ou 'wifi' (rede sem fio)."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('info', 'ping', 'wifi') e target opcional.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["info", "ping", "wifi"],
                    "description": "Ação: 'info' (IP local e público), 'ping' (teste de latência) ou 'wifi' (status do Wi-Fi).",
                },
                "target": {
                    "type": "string",
                    "description": "Host ou domínio para o teste de ping (padrão: '1.1.1.1' ou 'google.com').",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa diagnóstico de rede conforme a ação solicitada.

        Args:
            **kwargs: Dicionário contendo 'action' e 'target'.

        Returns:
            str: Relatório textual com as informações de rede.
        """
        action = kwargs.get("action", "info").lower()

        if action == "ping":
            target = kwargs.get("target") or "1.1.1.1"
            return self._test_ping(target)

        elif action == "wifi":
            return self._get_wifi_status()

        return self._get_network_info()

    def _get_network_info(self) -> str:
        """Coleta IP local, IP público e gateway padrão."""
        local_ip = "Desconhecido"
        try:
            # Obtém IP local via socket sem enviar pacotes externos
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("1.1.1.1", 80))
            local_ip = s.getsockname()[0]
            s.close()
        except Exception:
            pass

        # Obtém IP público com timeout curto
        public_ip = "Offline / Indisponível"
        try:
            r = requests.get("https://api.ipify.org?format=text", timeout=2.5)
            if r.status_code == 200 and r.text.strip():
                public_ip = r.text.strip()
        except Exception:
            pass

        report = [
            "🌐 Diagnóstico de Rede:",
            f"• IP Local (Rede Interna): {local_ip}",
            f"• IP Público (Internet)   : {public_ip}",
        ]

        # Verifica nome da interface ativa via ip
        try:
            res = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True, timeout=2)
            m = re.search(r"dev\s+([a-zA-Z0-9_\-]+)", res.stdout)
            if m:
                report.append(f"• Interface Ativa         : {m.group(1)}")
        except Exception:
            pass

        return "\n".join(report)

    def _test_ping(self, target: str) -> str:
        """Testa latência e perda de pacotes contra um servidor de destino."""
        target = target.replace("http://", "").replace("https://", "").split("/")[0].strip()
        try:
            cmd = ["ping", "-c", "3", "-W", "2", target]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode != 0:
                return f"Falha no teste de ping para '{target}': Host inalcançável ou sem resposta."

            output = res.stdout
            m_loss = re.search(r"(\d+(?:\.\d+)?%)\s+packet\s+loss", output)
            loss_str = m_loss.group(1) if m_loss else "0%"

            m_rtt = re.search(r"rtt\s+min/avg/max/mdev\s*=\s*([0-9\.]+)/([0-9\.]+)/([0-9\.]+)", output)
            if m_rtt:
                min_lat, avg_lat, max_lat = m_rtt.groups()
                return (
                    f"📶 Teste de Latência com '{target}':\n"
                    f"• Latência Média: {avg_lat} ms (mínimo: {min_lat} ms, máximo: {max_lat} ms)\n"
                    f"• Perda de Pacotes: {loss_str} (Conexão estável)"
                )
            return f"Teste de ping para '{target}' concluído com {loss_str} de perda de pacotes."
        except Exception as e:
            return f"Erro ao executar teste de ping: {e}"

    def _get_wifi_status(self) -> str:
        """Verifica a rede sem fio conectada via nmcli."""
        if not shutil.which("nmcli"):
            return "O utilitário 'nmcli' não está instalado para consulta de Wi-Fi."

        try:
            res = subprocess.run(
                ["nmcli", "-t", "-f", "active,ssid,signal,bars", "dev", "wifi"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            for line in res.stdout.splitlines():
                if line.startswith("yes:"):
                    parts = line.split(":")
                    ssid = parts[1] if len(parts) > 1 else "Conectado"
                    signal = parts[2] if len(parts) > 2 else "100"
                    bars = parts[3] if len(parts) > 3 else "▂▄▆█"
                    return f"📶 Wi-Fi Conectado: Rede '{ssid}' | Sinal: {signal}% ({bars})"

            return "Nenhuma rede Wi-Fi está ativa ou conectada no momento (você pode estar via cabo Ethernet)."
        except Exception as e:
            return f"Erro ao verificar status do Wi-Fi: {e}"
