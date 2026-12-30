"""
Skill de Sistema e Terminal Seguro.

Permite consulta de telemetria do computador (CPU, RAM, disco, bateria, data e hora)
e ajuste de volume de áudio via PipeWire/ALSA. Inclui guardrails rigorosos de segurança
com blocklist de comandos destrutivos (sudo, rm -rf, mkfs, dd, fork bombs, etc.).
"""

import os
import re
import shlex
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional, Tuple
import psutil
from skills.base import Skill
from skills.guardrails import SENSITIVE_RE, audit_log, confirm_user_action, is_private_path


class TerminalSkill(Skill):
    """
    Controlador de telemetria do sistema operacional e execução segura de comandos de terminal.
    """

    direct_actions = frozenset({"volume", "datetime"})

    # Lista de padrões e comandos de alto risco bloqueados por segurança (nunca permitidos)
    DANGEROUS_PATTERNS: List[str] = [
        r"\b(sudo|doas|su|pkexec|run0)\b",
        r"(?:^|[\s;|&`/\\])r['\"]?m\s+.*(-[a-zA-Z]*[rfRF]|--recursive|--force)",
        r"(?:^|[\s;|&`/\\])r['\"]?m\s+(?:-[a-zA-Z]+\s+)*(?:\.{1,2}(?:/\*?)?|/|~|\*|\$HOME|\$\{HOME\})(?:\s|$|[;|&])",
        r"\bfind\b.*(?:-delete|-exec\s+(?:/\S*/)?rm\b)",
        r"\bxargs\s+(?:/\S*/)?rm\b",
        r"\b(shutil\.rmtree|os\.remove|os\.unlink)\b",
        r"\b(mkfs|fdisk|cfdisk|sfdisk|gdisk|parted|wipefs|cryptsetup)\b",
        # dd lendo ou gravando em dispositivo de bloco real (pseudo-devices como /dev/zero ficam liberados)
        r"\bdd\b[^\n]*\bif=/dev/(sd[a-z]|nvme[0-9]|vd[a-z]|hd[a-z]|mmcblk[0-9]|loop[0-9]|sr[0-9]|disk|mapper|dm-)",
        r"\bdd\b[^\n]*\bof=\s*/dev/(sd[a-z]|nvme[0-9]|vd[a-z]|hd[a-z]|mmcblk[0-9]|loop[0-9]|sr[0-9]|disk|mapper|dm-)",
        r">\s*/dev/(sd[a-z]|nvme[0-9]|vd[a-z]|loop[0-9])",
        r"\b(shutdown|reboot|poweroff|halt|init\s+[06])\b",
        r"\bsystemctl\s+(poweroff|reboot|halt)\b",
        r":\(\)\s*\{\s*:\|:&\s*\};:",
        # Qualquer shell após um pipe de download ou substituição de processo (sh, bash, zsh, dash, ksh...)
        r"(curl|wget)\s+.*\|\s*[a-z]*sh\b",
        r"\b(?:ba|z|da)?sh\s*<\s*\(\s*(?:curl|wget)\b",
        # chmod com permissões perigosas (aceita zeros à esquerda e flags intermediárias) sobre raiz/home/cwd
        r"\bchmod\s+(?:-[a-zA-Z]+\s+)*0*(?:777|000)\s+(?:/|~|\$HOME|\.)",
        # chown recursivo (flag em qualquer posição) sobre raiz ou home
        r"\bchown\b(?=.*\s-[a-zA-Z]*R\b)(?=.*(?:\s/|~|\$HOME))",
        # Execução inline por interpretador que chama os.system/subprocess/rm/dispositivo
        r"\b(python3?|perl|ruby|node|php)\b.*\s-(?:c|e)\b.*(?:os\.system|subprocess|\brm\s|shutil|unlink|/dev/)",
    ]

    # Comandos que apenas leem informação e podem rodar sem perguntar. Todo o resto pede autorização:
    # o comando é escrito pelo modelo, que pode errar ou ser induzido pelo conteúdo de uma página.
    READ_ONLY_COMMANDS = frozenset({
        "ls", "pwd", "whoami", "id", "groups", "uname", "uptime", "date", "cal", "df", "du", "free", "ps",
        "lsblk", "lscpu", "lsusb", "lspci", "lsmod", "sensors", "which", "whereis", "wc", "head", "tail",
        "cat", "grep", "cut", "stat", "file", "echo", "nproc", "ss", "fastfetch", "jq", "rg", "fd",
        "journalctl", "realpath", "basename", "dirname",
    })
    READ_ONLY_SUBCOMMANDS = {
        "systemctl": {"status", "is-active", "is-enabled", "list-units", "list-timers"},
        "git": {"status", "log", "diff", "show", "branch", "tag", "remote", "rev-parse", "describe",
                "blame", "shortlog", "ls-files", "reflog", "stash"},
        "docker": {"ps", "images", "stats", "logs"},
        "pacman": {"-Q", "-Qe", "-Qi", "-Qs", "-Qu", "-Qdt", "-Ss", "-Si"},
        "ip": {"a", "addr", "route", "-br"},
    }
    # Subcomandos do git que só lêem, com qualquer opção: as de escrever (push, commit, checkout...)
    # continuam pedindo autorização
    GIT_READ_SUBCOMMANDS = frozenset({"status", "log", "diff", "show", "blame", "rev-parse", "describe", "shortlog",
                                       "ls-files", "reflog"})
    # 'git branch', 'git tag' e 'git remote' listam sem argumentos, mas criam, apagam e cadastram com um:
    # só valem como leitura com bandeiras de listagem
    GIT_LIST_FLAGS = frozenset({"-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose", "--list", "-l",
                                 "-q", "--quiet", "--show-current", "--no-color"})
    # Opções que tiram um comando da categoria "só leitura": gravam, executam configuração,
    # varrem pastas ocultas ou mostram variáveis de ambiente de outros processos.
    UNSAFE_OPTIONS = {
        "fastfetch": re.compile(r".*"),
        "file": re.compile(r"-\w*[Cf]|--(?:compile|files-from)"),
        "grep": re.compile(r"-\w*[rRdf]|--(?:rec|deref|dir|file)"),
        "ps": re.compile(r"\w*e\w*$|.*environ"),
        "ss": re.compile(r"-\w*K|--kill"),
        "git": re.compile(r"--(?:output|ext-diff|textconv)"),
    }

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
            "Diagnostica o computador no Linux: verifica uso de RAM, CPU, disco e bateria ('status'), "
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
                    "description": "Serviço systemd, para 'service', ex.: 'docker'.",
                },
                "volume_param": {
                    "type": "string",
                    "description": "Parâmetro de volume (ex: '+10%', '-10%', '50%', 'mute', 'unmute').",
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
            if svc.startswith("-") or not re.fullmatch(r"[A-Za-z0-9@._:-]+", svc):
                audit_log("terminal", "service", svc, "BLOCKED: invalid_service_name")
                return "Erro: Nome de serviço inválido."

            try:
                # Verifica status oficial via systemd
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
                "🩺 Diagnóstico Geral do Computador:",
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
            return self._volume(str(kwargs.get("volume_param") or ""))

        elif action == "exec":
            cmd = kwargs.get("command", "")
            if not cmd:
                return "Erro: Nenhum comando informado para execução."

            safe, reason = self._is_safe_command(cmd)
            if not safe:
                audit_log("terminal", "exec", cmd, f"BLOCKED: {reason}")
                return f"🛡️ Bloqueio de Segurança: O comando '{cmd}' foi impedido ({reason})."

            from config import config

            code_approved = bool(kwargs.get("_code_approved", False))
            if config.CODE_MODE:
                from core import code_tools

                status, code_reason = code_tools.check_command_safety(
                    cmd, approval_mode=getattr(config, "CODE_APPROVAL", "ask")
                )
                if status == "block":
                    audit_log("terminal", "exec", cmd, f"BLOCKED_CODE_MODE: {code_reason}")
                    return f"🛡️ {code_reason}"
                if status == "confirm" and not code_approved and not self._confirm_destructive_command(cmd):
                    audit_log("terminal", "exec", cmd, "DENIED_BY_USER")
                    return f"🛡️ Autorização Negada: O comando '{cmd}' exige confirmação explícita do usuário e foi cancelado."
            elif self._requires_confirmation(cmd) and not self._confirm_destructive_command(cmd):
                audit_log("terminal", "exec", cmd, "DENIED_BY_USER")
                return f"🛡️ Autorização Negada: O comando '{cmd}' exige confirmação explícita do usuário e foi cancelado."

            audit_log("terminal", "exec", cmd, "ALLOWED")

            try:
                from core.agent import agent

                run_cwd = str(config.active_workspace()) if config.CODE_MODE else str(os.path.expanduser("~"))
                run_timeout = 30.0 if config.CODE_MODE else 8.0
                proc = subprocess.Popen(
                    cmd,
                    shell=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    cwd=run_cwd,
                )
                agent.register_process(proc)
                try:
                    stdout, stderr = proc.communicate(timeout=run_timeout)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    return f"Tempo limite esgotado ({int(run_timeout)}s) na execução de: {cmd}"
                finally:
                    agent.unregister_process(proc)
                output = (stdout or "").strip() or (stderr or "").strip()
                if len(output) > 3000:
                    output = output[:3000] + "... [saída truncada]"
                return f"Retorno do comando (código {proc.returncode}):\n{output}"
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
        Exige autorização para tudo que não for comprovadamente uma consulta inofensiva.
        """
        if any(re.search(pattern, cmd, re.IGNORECASE) for pattern in self.CONFIRM_PATTERNS):
            return True
        return not self._is_read_only(cmd)

    def _is_read_only(self, cmd: str) -> bool:
        """
        Aceita apenas comandos de leitura sem metacaracteres de shell sobre arquivos não privados.
        Redirecionar, encadear, usar pipes, variáveis ou curingas exige autorização.
        """
        if re.search(r"[|;&<>`$*?\[\]{}()\\\n]", cmd) or SENSITIVE_RE.search(cmd):
            return False
        for segment in cmd.split("|"):
            try:
                parts = shlex.split(segment)
            except ValueError:
                return False
            if not parts:
                return False
            name, args = parts[0], parts[1:]
            if name == "git":
                # O git aceita opções globais (-C pasta, -c chave=valor) antes do subcomando
                if not self._git_read_only(args):
                    return False
            elif name not in self.READ_ONLY_COMMANDS and (
                not args or args[0] not in self.READ_ONLY_SUBCOMMANDS.get(name, ())
            ):
                return False
            unsafe = self.UNSAFE_OPTIONS.get(name)
            if unsafe and any(unsafe.match(arg) for arg in args):
                return False
            if any(self._touches_private_path(arg) for arg in args):
                return False
        return True

    def _git_read_only(self, args: List[str]) -> bool:
        """
        Se os argumentos depois de 'git' formam uma consulta. As opções globais são puladas; o primeiro
        subcomando decide: os de leitura valem com qualquer opção, e os que listam só valem com bandeiras
        de listagem, porque 'git branch nome', 'git tag nome' e 'git remote add ...' escrevem.
        """
        index, subcommand = 0, ""
        while index < len(args):
            token = args[index]
            if token in ("-c", "--config-env") or token.startswith(("-c=", "--config-env=")):
                return False
            if token == "-C":
                index += 2
                continue
            if token.startswith("-"):
                index += 1
                continue
            subcommand, index = token, index + 1
            break
        rest = args[index:]
        if subcommand in self.GIT_READ_SUBCOMMANDS:
            return True
        if subcommand == "branch":
            # Sem argumentos lista; com bandeiras de listagem também. Nome solto cria ou apaga
            return all(flag in self.GIT_LIST_FLAGS for flag in rest)
        if subcommand == "tag":
            return not rest or all(flag.startswith("-") for flag in rest)
        if subcommand == "remote":
            return not rest or all(flag in {"-v", "--verbose"} for flag in rest)
        if subcommand == "stash":
            return bool(rest) and rest[0] == "list"
        return False

    @staticmethod
    def _touches_private_path(arg: str) -> bool:
        """Avalia um argumento como caminho, inclusive em '--opção=caminho' e 'revisão:caminho'."""
        if arg.startswith("-"):
            return "." in arg or "/" in arg or "~" in arg
        return any(is_private_path(Path(piece)) for piece in {arg, *re.split(r"[=:]", arg)} if piece)

    def _volume(self, param: str) -> str:
        """Ajusta ou consulta o volume pelo WirePlumber ou, sem ele, pelo PulseAudio: '+10%', '-10%', '50%', 'mute', 'unmute' ou 'toggle'."""
        sink = "@DEFAULT_AUDIO_SINK@"
        param = param.strip().lower().replace(" ", "")
        mute = {"mute": "1", "unmute": "0", "toggle": "toggle"}.get(param)
        level = re.fullmatch(r"([+-]?)(\d{1,3})%?([+-]?)", param)
        if param and not mute and not level:
            return f"Erro: volume '{param}' inválido. Use '50%', '+10%', '-10%', 'mute' ou 'unmute'."
        if not shutil.which("wpctl"):
            return self._volume_pulse(mute, f"{level[1] or level[3]}{min(100, int(level[2]))}%" if level else "")
        try:
            if mute:
                subprocess.run(["wpctl", "set-mute", sink, mute], check=True, capture_output=True, timeout=3)
            elif level:
                # O wpctl espera o sinal no fim ('10%+'); no início ele seria lido como opção
                value = f"{min(100, int(level[2]))}%{level[1] or level[3]}"
                subprocess.run(["wpctl", "set-mute", sink, "0"], capture_output=True, timeout=3)
                subprocess.run(["wpctl", "set-volume", "-l", "1.0", sink, value], check=True, capture_output=True, timeout=3)
            out = subprocess.run(["wpctl", "get-volume", sink], check=True, capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError) as e:
            return f"Erro: não foi possível acessar o volume ({e})."

        current = re.search(r"(\d+\.\d+)", out)
        percent = round(float(current[1]) * 100) if current else 0
        return f"Som no mudo (volume em {percent}%)." if "MUTED" in out else f"Volume em {percent}%."

    @staticmethod
    def _volume_pulse(mute: Optional[str], level: str) -> str:
        """Volume em sistemas sem o WirePlumber (Ubuntu 22.04, Debian 11...)."""

        def pactl(*args: str) -> str:
            return subprocess.run(
                ["pactl", args[0], "@DEFAULT_SINK@", *args[1:]], check=True, capture_output=True, text=True, timeout=3,
                env={**os.environ, "LC_ALL": "C"},
            ).stdout

        def current() -> int:
            match = re.search(r"(\d+)%", pactl("get-sink-volume"))
            return int(match[1]) if match else 0

        try:
            if mute:
                pactl("set-sink-mute", mute)
            elif level:
                pactl("set-sink-mute", "0")
                pactl("set-sink-volume", level)
                # Diferente do wpctl, o pactl deixa passar de 100% e distorcer o som
                if current() > 100:
                    pactl("set-sink-volume", "100%")
            percent, muted = current(), "yes" in pactl("get-sink-mute")
        except (OSError, subprocess.SubprocessError) as e:
            return f"Erro: não foi possível acessar o volume ({e})."
        return f"Som no mudo (volume em {percent}%)." if muted else f"Volume em {percent}%."

    def _confirm_destructive_command(self, cmd: str) -> bool:
        """
        Solicita confirmação interativa [s/N] no terminal antes de executar comando destrutivo.
        Em ambientes não interativos, nega por padrão.
        """
        return confirm_user_action("terminal:exec", cmd)
