"""
Skill de Diagnóstico de Rede e Conectividade para Linux.

Permite consultar endereços IP (local e público), medir latência em tempo real (ping)
e verificar a rede Wi-Fi conectada através de utilitários nativos (ip, ping, nmcli).
"""

import re
import shutil
import socket
import subprocess
from typing import Any
import requests
from config import config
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
            "Diagnostica conexões de rede, Wi-Fi e Bluetooth: consulta IP (local e público), "
            "testa latência (ping), mostra detalhes do Wi-Fi conectado ('wifi'), lista redes Wi-Fi "
            "disponíveis/abertas ('wifi_scan') e verifica dispositivos Bluetooth ('bluetooth')."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('info', 'ping', 'wifi', 'wifi_scan', 'bluetooth') e target opcional.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["info", "ping", "wifi", "wifi_scan", "bluetooth"],
                    "description": (
                        "Ação: 'info' (IP local/público e interfaces), 'ping' (latência), "
                        "'wifi' (rede Wi-Fi conectada e detalhes), 'wifi_scan' (redes Wi-Fi disponíveis/livres) "
                        "ou 'bluetooth' (status e dispositivos Bluetooth)."
                    ),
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

        elif action == "wifi_scan":
            return self._scan_wifi_networks()

        elif action == "bluetooth":
            return self._get_bluetooth_status()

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
        if not config.OFFLINE_MODE:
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
        if not target:
            return "Informe um destino válido para o teste de ping."
        try:
            # '--' impede que um destino iniciado por '-' seja interpretado como opção do ping
            cmd = ["ping", "-c", "3", "-W", "2", "--", target]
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
        """Verifica a rede sem fio conectada instantaneamente (--rescan no) com detalhes de sinal/banda/velocidade."""
        if not shutil.which("nmcli"):
            return "O utilitário 'nmcli' não está instalado para consulta de Wi-Fi."

        try:
            res = subprocess.run(
                ["nmcli", "-t", "-f", "active,ssid,signal,bars,freq,rate,security", "dev", "wifi", "list", "--rescan", "no"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            for line in res.stdout.splitlines():
                if line.startswith("yes:"):
                    parts = line.split(":")
                    ssid = parts[1] if len(parts) > 1 and parts[1] else "Conectado"
                    signal = parts[2] if len(parts) > 2 else "?"
                    bars = parts[3] if len(parts) > 3 else ""
                    freq = parts[4] if len(parts) > 4 else ""
                    rate = parts[5] if len(parts) > 5 else ""
                    sec = parts[6] if len(parts) > 6 and parts[6] else "Aberta"
                    details = [f"Sinal: {signal}% {bars}".strip()]
                    if freq:
                        details.append(f"Frequência: {freq}")
                    if rate:
                        details.append(f"Velocidade: {rate}")
                    details.append(f"Segurança: {sec}")
                    return f"📶 Wi-Fi Conectado: '{ssid}' | " + " | ".join(details)

            # Fallback rápido via conexões ativas (caso cache de scan esteja vazio ou Ethernet)
            conn = subprocess.run(
                ["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            wifi_conns = []
            other_conns = []
            for line in conn.stdout.splitlines():
                parts = line.split(":")
                if len(parts) < 3 or parts[1] == "loopback":
                    continue
                if "wireless" in parts[1]:
                    wifi_conns.append(f"'{parts[0]}' (interface {parts[2]})")
                else:
                    other_conns.append(f"{parts[0]} ({parts[1]}, {parts[2]})")
            if wifi_conns:
                return "📶 Wi-Fi Conectado: " + ", ".join(wifi_conns)
            if other_conns:
                return "Nenhuma rede Wi-Fi ativa no momento. Conexões ativas: " + ", ".join(other_conns)
            return "Nenhuma rede Wi-Fi está ativa ou conectada no momento."
        except Exception as e:
            return f"Erro ao verificar status do Wi-Fi: {e}"

    def _scan_wifi_networks(self) -> str:
        """Lista redes Wi-Fi disponíveis ao redor, destacando redes abertas/livres."""
        if not shutil.which("nmcli"):
            return "O utilitário 'nmcli' não está instalado para varredura de Wi-Fi."

        try:
            res = subprocess.run(
                ["nmcli", "-t", "-f", "active,ssid,signal,security", "dev", "wifi", "list"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            networks = []
            seen = set()
            for line in res.stdout.splitlines():
                parts = line.split(":")
                if len(parts) < 4:
                    continue
                active, ssid, signal, sec = parts[0], parts[1].strip(), parts[2], parts[3].strip()
                if not ssid or ssid in seen:
                    continue
                seen.add(ssid)
                is_open = sec in ("", "--")
                tag_open = " [ABERTA/LIVRE]" if is_open else f" [{sec}]"
                tag_active = " (conectada)" if active == "yes" else ""
                networks.append((int(signal) if signal.isdigit() else 0, f"• {ssid}{tag_active} — Sinal: {signal}%{tag_open}"))

            if not networks:
                return "Nenhuma rede Wi-Fi encontrada no alcance no momento."

            networks.sort(key=lambda x: x[0], reverse=True)
            lines = [item[1] for item in networks[:10]]
            return "📡 Redes Wi-Fi disponíveis:\n" + "\n".join(lines)
        except Exception as e:
            return f"Erro ao escanear redes Wi-Fi: {e}"

    def _get_bluetooth_status(self) -> str:
        """Verifica estado do adaptador Bluetooth e dispositivos pareados/conectados via bluetoothctl."""
        if not shutil.which("bluetoothctl"):
            return "O utilitário 'bluetoothctl' não está instalado no sistema."

        try:
            show_res = subprocess.run(["bluetoothctl", "show"], capture_output=True, text=True, timeout=3)
            powered = "Desconhecido"
            for line in show_res.stdout.splitlines():
                if "Powered:" in line:
                    powered = "Ligado" if "yes" in line.lower() else "Desligado"
                    break

            conn_res = subprocess.run(["bluetoothctl", "devices", "Connected"], capture_output=True, text=True, timeout=3)
            connected = [l.replace("Device ", "").strip() for l in conn_res.stdout.splitlines() if l.strip().startswith("Device ")]

            all_res = subprocess.run(["bluetoothctl", "devices"], capture_output=True, text=True, timeout=3)
            paired = [l.replace("Device ", "").strip() for l in all_res.stdout.splitlines() if l.strip().startswith("Device ")]

            report = [f"🔵 Bluetooth: {powered}"]
            if connected:
                report.append("• Conectados agora: " + ", ".join(connected))
            else:
                report.append("• Conectados agora: Nenhum")
            if paired:
                report.append("• Pareados (" + str(len(paired)) + "): " + ", ".join(paired[:8]))
            return "\n".join(report)
        except Exception as e:
            return f"Erro ao consultar Bluetooth: {e}"
