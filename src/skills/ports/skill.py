"""
Skill de Mapeamento de Portas e Sockets de Rede para Linux (ss / lsof).

Permite inspecionar rapidamente quais portas TCP/UDP locais estão abertas e em escuta,
descobrir qual processo/PID está ocupando uma porta específica (ex: 8080, 3000, 3306, 11434)
e visualizar conexões ativas de rede sem necessidade de privilégios de superusuário.
"""

import re
import shutil
import subprocess
from typing import Any, List, Optional
from skills.base import Skill


class PortsSkill(Skill):
    """
    Controlador de inspeção de sockets e portas locais.
    """

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'ports'
        """
        return "ports"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para mapeamento de portas e processos ouvintes.
        """
        return (
            "Inspeciona portas e conexões de rede locais via 'ss' e 'lsof': 'list' para listar portas abertas em escuta (LISTEN), "
            "'check' para identificar qual processo/PID está usando uma porta específica (ex: 8080, 3000, 11434), "
            "e 'connections' para listar conexões de rede estabelecidas."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('list', 'check', 'connections') e port opcional.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "check", "connections"],
                    "description": "Ação: 'list' (portas em escuta), 'check' (verificar processo em porta específica) ou 'connections' (conexões ativas).",
                },
                "port": {
                    "type": "string",
                    "description": "Número da porta a ser inspecionada quando action for 'check' (ex: '8080', '3000', '11434').",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a inspeção de portas e processos de rede.

        Args:
            **kwargs: Dicionário contendo 'action' e 'port'.

        Returns:
            str: Relatório textual com as portas ou processo identificado.
        """
        action = kwargs.get("action", "list").lower()
        port = str(kwargs.get("port", "")).strip()

        if action == "check" or port:
            return self._check_port(port)

        elif action == "connections":
            return self._list_connections()

        return self._list_listening_ports()

    def _list_listening_ports(self) -> str:
        """Lista as portas locais que estão abertas e em escuta (LISTEN)."""
        if not shutil.which("ss"):
            return "O utilitário 'ss' não foi encontrado no sistema."

        try:
            # -t (tcp), -u (udp), -l (listening), -n (numeric), -p (processes)
            cmd = ["ss", "-tulnp"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            lines = res.stdout.splitlines()
            if len(lines) <= 1:
                return "Nenhuma porta em escuta foi identificada."

            parsed: List[str] = []
            for line in lines[1:]:
                parts = line.split()
                if len(parts) >= 5:
                    proto = parts[0]
                    local_addr = parts[4]
                    # Extrai processo se disponível
                    proc_info = ""
                    if len(parts) >= 7 and "users:" in parts[6]:
                        m = re.search(r'\("([^"]+)",pid=(\d+)', parts[6])
                        if m:
                            proc_info = f" -> {m.group(1)} (PID {m.group(2)})"

                    # Extrai a porta
                    port_str = local_addr.rsplit(":", 1)[-1]
                    parsed.append(f"• {proto.upper():<4} Porta {port_str:<6} em {local_addr}{proc_info}")

            # Remove duplicados preservando ordem
            seen = set()
            unique_ports = []
            for p in parsed:
                if p not in seen:
                    seen.add(p)
                    unique_ports.append(p)

            return "🔌 Portas Locais Abertas (LISTEN):\n" + "\n".join(unique_ports[:20])
        except Exception as e:
            return f"Erro ao inspecionar portas: {e}"

    def _check_port(self, port_str: str) -> str:
        """Verifica qual processo está utilizando uma porta específica."""
        # Extrai dígitos da porta
        m_digit = re.search(r"(\d+)", port_str)
        if not m_digit:
            return "Informe o número da porta a verificar (ex: 8080, 3000, 11434)."

        port = int(m_digit.group(1))

        # Tentativa 1: lsof (mais descritivo para nomes de processo)
        if shutil.which("lsof"):
            try:
                cmd = ["lsof", f"-i:{port}", "-sTCP:LISTEN", "-P", "-n"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                lines = res.stdout.strip().splitlines()
                if len(lines) > 1:
                    header = lines[0]
                    content = lines[1:]
                    return f"🔌 Processo escutando na porta {port}:\n" + "\n".join(content)
            except Exception:
                pass

        # Tentativa 2: ss
        if shutil.which("ss"):
            try:
                cmd = ["ss", "-tulnp", f"sport = :{port}"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                out = res.stdout.strip()
                if out and out.count("\n") >= 1:
                    return f"🔌 Status da porta {port} (via ss):\n{out}"
            except Exception:
                pass

        return f"A porta {port} não parece estar sendo utilizada por nenhum processo no momento (livre)."

    def _list_connections(self) -> str:
        """Lista conexões ativas estabelecidas (ESTAB)."""
        if not shutil.which("ss"):
            return "O utilitário 'ss' não foi encontrado."

        try:
            cmd = ["ss", "-tun", "state", "established"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            lines = res.stdout.strip().splitlines()
            if len(lines) <= 1:
                return "Nenhuma conexão TCP/UDP ativa estabelecida no momento."

            preview = lines[:15]
            return f"🌐 Conexões de Rede Ativas ({len(lines)-1} conexões detectadas):\n" + "\n".join(preview)
        except Exception as e:
            return f"Erro ao listar conexões ativas: {e}"
