"""
Skill de Controle de Mídia (música e vídeo em reprodução).

Conversa com qualquer player compatível com MPRIS (Spotify, Firefox, Chromium, VLC, Elisa...)
diretamente pelo D-Bus da sessão, usando o 'busctl' que já acompanha o systemd.
"""

import json
import shutil
import subprocess
from typing import Any, List, Optional

from skills.base import Skill

_PREFIX = "org.mpris.MediaPlayer2."
_PATH = "/org/mpris/MediaPlayer2"
_IFACE = "org.mpris.MediaPlayer2.Player"


class MediaSkill(Skill):
    """
    Controlador de players de mídia via MPRIS.
    """

    direct_actions = frozenset({"*"})

    METHODS = {
        "play": ("Play", "Reprodução retomada"),
        "pause": ("Pause", "Reprodução pausada"),
        "toggle": ("PlayPause", "Reprodução alternada"),
        "next": ("Next", "Próxima faixa"),
        "previous": ("Previous", "Faixa anterior"),
        "stop": ("Stop", "Reprodução encerrada"),
    }

    @property
    def name(self) -> str:
        """Identificador único da ferramenta."""
        return "media"

    @property
    def description(self) -> str:
        """Descrição da ferramenta para o LLM."""
        return (
            "Controla a música ou o vídeo que JÁ está tocando (pausar, continuar, próxima, anterior) e lê apenas o título do player via MPRIS. "
            "Para OUVIR o áudio e identificar/reconhecer qual música está tocando (SongRec/Shazam), use a ferramenta 'song'. "
            "Não procura nem inicia músicas novas: para tocar algo, abra no YouTube pelo navegador."
        )

    @property
    def parameters(self) -> dict:
        """Schema dos parâmetros aceitos pela ferramenta."""
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": [*self.METHODS, "status"]},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """Executa o comando no player que estiver tocando ou, na falta dele, no primeiro aberto."""
        if not shutil.which("busctl"):
            return "Erro: o utilitário 'busctl' (systemd) não está disponível."

        action = str(kwargs.get("action") or "status").lower()
        player = self._pick_player()
        if not player:
            return "Erro: nenhum player de mídia está aberto no momento."

        if action == "status":
            return self._status(player)
        if action not in self.METHODS:
            return f"Erro: ação de mídia '{action}' não reconhecida."

        method, done = self.METHODS[action]
        result = self._busctl("call", player, _PATH, _IFACE, method)
        label = self._label(player)
        return f"{done} no {label}." if result is not None else f"O {label} não aceitou o comando."

    @staticmethod
    def _busctl(*args: str) -> Optional[str]:
        try:
            res = subprocess.run(["busctl", "--user", "--json=short", *args], capture_output=True, text=True, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return res.stdout if res.returncode == 0 else None

    def _property(self, player: str, prop: str) -> Any:
        raw = self._busctl("get-property", player, _PATH, _IFACE, prop)
        try:
            return json.loads(raw)["data"] if raw else None
        except (ValueError, KeyError):
            return None

    def _players(self) -> List[str]:
        try:
            names = json.loads(self._busctl("list") or "[]")
        except ValueError:
            return []
        return [n["name"] for n in names if n.get("name", "").startswith(_PREFIX) and "playerctld" not in n["name"]]

    def _pick_player(self) -> Optional[str]:
        players = self._players()
        ranking = {"Playing": 0, "Paused": 1}
        return min(players, key=lambda p: ranking.get(self._property(p, "PlaybackStatus"), 2), default=None)

    @staticmethod
    def _label(player: str) -> str:
        return player[len(_PREFIX):].split(".")[0].replace("-", " ").title()

    def _status(self, player: str) -> str:
        metadata = self._property(player, "Metadata") or {}
        title = (metadata.get("xesam:title") or {}).get("data")
        artists = (metadata.get("xesam:artist") or {}).get("data") or []
        if not title:
            return f"O {self._label(player)} está aberto, mas sem nada tocando."
        state = "Tocando" if self._property(player, "PlaybackStatus") == "Playing" else "Pausado"
        credit = f", de {', '.join(artists)}" if any(artists) else ""
        return f"{state} no {self._label(player)}: {title}{credit}."
