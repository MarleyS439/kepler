"""
Skill de Temporizador, Pomodoro e Alarmes Assíncronos em Segundo Plano.

Permite ao usuário definir cronômetros de contagem regressiva por tempo determinado
sem travar ou bloquear a conversa do assistente. Ao concluir o tempo, dispara uma
notificação de alta prioridade na área de trabalho e alerta sonoro no sistema Linux.
"""

import re
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List
from config import config
from skills.base import Skill


class TimerSkill(Skill):
    """
    Controlador de temporizadores e alarmes assíncronos.
    """

    direct_actions = frozenset({"*"})

    _active_timers: List[Dict[str, Any]] = []
    _lock = threading.Lock()

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'timer'
        """
        return "timer"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para criar, consultar e cancelar cronômetros.
        """
        return (
            "Gerencia temporizadores e alarmes em segundo plano (Pomodoro, café, lembretes de tempo curto). "
            "Ações: 'set' para definir novo timer (com 'duration' em segundos ou '10m', '30s', '1h'), "
            "'status' para listar timers ativos e 'cancel' para cancelar um timer."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('set', 'status', 'cancel'), duration e label.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["set", "status", "cancel"],
                    "description": "Ação: 'set' para novo timer, 'status' para verificar timers ativos ou 'cancel' para cancelar.",
                },
                "duration": {
                    "type": "string",
                    "description": "Duração do timer (ex: '10m', '25m', '30s', '1h', '300' segundos).",
                },
                "label": {
                    "type": "string",
                    "description": "Nome ou motivo do timer (ex: 'Café', 'Pomodoro', 'Pausa', 'Forno'). Padrão: 'Timer'.",
                },
            },
            "required": ["action"],
        }

    def _parse_duration(self, raw: str) -> int:
        """
        Converte representações textuais de tempo em segundos inteiros.

        Args:
            raw: Texto bruto da duração (ex: '15m', '25 minutos', '1h30m', '45s').

        Returns:
            int: Quantidade total em segundos (mínimo 1 segundo).
        """
        if not raw:
            return 60

        raw = str(raw).lower().strip()

        # Se for número direto
        if raw.isdigit():
            return max(1, int(raw))

        total_seconds = 0
        hours = re.search(r"(\d+)\s*(?:h|hora|horas)", raw)
        mins = re.search(r"(\d+)\s*(?:m|min|minuto|minutos)", raw)
        secs = re.search(r"(\d+)\s*(?:s|seg|segundo|segundos)", raw)

        if hours:
            total_seconds += int(hours.group(1)) * 3600
        if mins:
            total_seconds += int(mins.group(1)) * 60
        if secs:
            total_seconds += int(secs.group(1))

        if total_seconds == 0:
            # Fallback para extração de dígitos simples
            m = re.search(r"(\d+)", raw)
            if m:
                # Se disse "10", assume minutos por padrão conversacional
                val = int(m.group(1))
                return val * 60 if val <= 180 else val

        return max(1, total_seconds or 60)

    def execute(self, **kwargs: Any) -> str:
        """
        Executa criação, consulta ou cancelamento de temporizadores.

        Args:
            **kwargs: Dicionário contendo 'action', 'duration' e 'label'.

        Returns:
            str: Mensagem de confirmação ou listagem de status.
        """
        action = kwargs.get("action", "set").lower()
        label = kwargs.get("label") or "Timer"

        if action == "status":
            return self._list_timers()

        elif action == "cancel":
            # Sem rótulo, "cancele o timer" vale para os que estiverem ativos
            return self._cancel_timer(kwargs.get("label") or "todos")

        # Ação 'set'
        raw_dur = kwargs.get("duration", "5m")
        seconds = self._parse_duration(raw_dur)
        human_dur = self._format_seconds(seconds)

        timer_id = len(self._active_timers) + 1
        end_time = time.time() + seconds

        timer_info = {
            "id": timer_id,
            "label": label,
            "end_time": end_time,
            "seconds": seconds,
            "cancelled": False,
        }

        with self._lock:
            self._active_timers.append(timer_info)

        def _worker():
            # Aguarda a contagem em fatias pequenas para checar cancelamento
            while time.time() < end_time:
                if timer_info.get("cancelled", False):
                    return
                time.sleep(0.5)

            if timer_info.get("cancelled", False):
                return

            # Dispara alerta sonoro e notificação de desktop
            self._notify_completion(label, human_dur)

            with self._lock:
                if timer_info in self._active_timers:
                    self._active_timers.remove(timer_info)

        t = threading.Thread(target=_worker, daemon=True)
        t.start()

        return f"⏰ Temporizador de {human_dur} iniciado para '{label}'! Você será avisado assim que concluir."

    def _format_seconds(self, total_secs: int) -> str:
        """Formata segundos em texto amigável (ex: '15 minutos', '1 hora e 30 minutos')."""
        h = total_secs // 3600
        m = (total_secs % 3600) // 60
        s = total_secs % 60

        parts = []
        if h > 0:
            parts.append(f"{h} hora{'s' if h > 1 else ''}")
        if m > 0:
            parts.append(f"{m} minuto{'s' if m > 1 else ''}")
        if s > 0 and h == 0:
            parts.append(f"{s} segundo{'s' if s > 1 else ''}")
        return " e ".join(parts) if parts else "1 minuto"

    def _list_timers(self) -> str:
        """Lista os temporizadores ativos e o tempo restante."""
        with self._lock:
            now = time.time()
            active = [t for t in self._active_timers if t["end_time"] > now and not t.get("cancelled")]

        if not active:
            return "Nenhum temporizador ativo no momento."

        lines = ["⏰ Temporizadores Ativos:"]
        for idx, t in enumerate(active, 1):
            remaining = int(t["end_time"] - now)
            rem_str = self._format_seconds(remaining)
            lines.append(f"{idx}. '{t['label']}': restam {rem_str}")
        return "\n".join(lines)

    def _cancel_timer(self, label: str) -> str:
        """Cancela um temporizador em andamento."""
        with self._lock:
            cancelled_count = 0
            for t in self._active_timers:
                if label.lower() in t["label"].lower() or label == "all" or label == "todos":
                    t["cancelled"] = True
                    cancelled_count += 1
            self._active_timers = [t for t in self._active_timers if not t.get("cancelled")]

        if cancelled_count > 0:
            target = "Temporizadores cancelados" if label in ("all", "todos") else f"Temporizador '{label}' cancelado"
            return f"{target} com sucesso."
        if label in ("all", "todos"):
            return "Nenhum temporizador ativo para cancelar."
        return f"Nenhum temporizador encontrado correspondente a '{label}'."

    def _notify_completion(self, label: str, duration: str) -> None:
        """Emite notificação desktop no Linux e alerta sonoro."""
        # 1. Notificação nativa via notify-send
        if shutil.which("notify-send"):
            try:
                subprocess.Popen(
                    [
                        "notify-send",
                        f"⏰ {config.ASSISTANT_NAME}: temporizador concluído",
                        f"O tempo de {duration} para '{label}' chegou ao fim!",
                        "-u", "critical",
                        "-i", "alarm",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass

        # 2. Tenta tocar um bip suave do sistema
        for sound_player, sound_file in [
            ("canberra-gtk-play", "--id=complete"),
            ("paplay", "/usr/share/sounds/freedesktop/stereo/complete.oga"),
            ("pw-play", "/usr/share/sounds/freedesktop/stereo/complete.oga"),
        ]:
            if shutil.which(sound_player.split()[0]):
                try:
                    cmd = sound_player.split() + ([sound_file] if sound_file.startswith("-") or sound_file.endswith(".oga") else [])
                    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    break
                except Exception:
                    continue
