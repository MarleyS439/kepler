"""
Localização do usuário: o local salvo com /location ou, na falta dele, a posição estimada pelas redes Wi-Fi.
"""

import re
import shutil
import subprocess
import time
from typing import Any, Dict, List, NamedTuple, Optional

import requests

from core import settings
from skills.guardrails import confirm_user_action

# Acima disto a posição serve para dizer a região, não para procurar algo "por perto"
PRECISE_METERS = 1500
_CACHE_SECONDS = 600

USER_AGENT = {"User-Agent": "LocalVoiceAssistant/1.0", "Accept-Language": "pt-BR,pt;q=0.9"}


class LocationError(Exception):
    """Não foi possível localizar; a mensagem pode ser mostrada ao usuário."""


class Place(NamedTuple):
    """Um ponto no mapa."""

    name: str
    lat: float
    lon: float
    # Margem de erro em metros; 0 para endereços informados pelo usuário
    accuracy: float = 0.0

    @property
    def precise(self) -> bool:
        """Indica se a posição é boa o bastante para buscar arredores e traçar rotas."""
        return self.accuracy <= PRECISE_METERS


_detected: Optional[Place] = None
_detected_at = 0.0


def saved_place() -> Optional[Place]:
    """Local definido pelo usuário."""
    data = settings.load().get("place")
    try:
        return Place(str(data["name"]), float(data["lat"]), float(data["lon"]))
    except (TypeError, KeyError, ValueError):
        return None


def save_place(place: Optional[Place]) -> None:
    """Salva o local do usuário, ou apaga com None."""
    settings.save(place={"name": place.name, "lat": place.lat, "lon": place.lon} if place else None)


def forget() -> None:
    """Apaga o local salvo, a posição detectada e a permissão de detectar."""
    global _detected
    _detected = None
    settings.save(place=None, location_consent=False)


def known_place() -> Optional[Place]:
    """Local já conhecido, sem consultar nada."""
    fresh = _detected and time.monotonic() - _detected_at < _CACHE_SECONDS
    return saved_place() or (_detected if fresh else None)


def current_place() -> Place:
    """
    Local salvo ou detectado.

    Raises:
        LocationError: Sem permissão ou sem resultado.
    """
    return known_place() or detect()


def detect() -> Place:
    """
    Estima a posição pelas redes Wi-Fi ao redor, com o serviço aberto BeaconDB. Sem correspondência, o
    serviço usa o IP, que indica no máximo a região.
    """
    global _detected, _detected_at
    if not settings.load().get("location_consent"):
        if not confirm_user_action(
            "descobrir sua localização",
            "Enviar ao BeaconDB (serviço aberto) os identificadores das redes Wi-Fi próximas. Vale para as próximas vezes.",
        ):
            raise LocationError("Não tenho permissão para detectar sua localização. Informe onde você está com /location <endereço>.")
        settings.save(location_consent=True)
    try:
        response = requests.post(
            "https://api.beacondb.net/v1/geolocate",
            json={"considerIp": True, "wifiAccessPoints": nearby_networks()}, headers=USER_AGENT, timeout=(4, 15),
        )
        data: Dict[str, Any] = response.json()
        place = Place("", float(data["location"]["lat"]), float(data["location"]["lng"]), float(data.get("accuracy") or 50_000))
    except (requests.exceptions.RequestException, KeyError, TypeError, ValueError):
        raise LocationError("Não consegui detectar sua localização. Informe onde você está com /location <endereço>.") from None
    _detected, _detected_at = place, time.monotonic()
    return place


def nearby_networks() -> List[Dict[str, Any]]:
    """Redes Wi-Fi visíveis, sem os nomes. Ignora as que pedem para não ser mapeadas e roteadores móveis."""
    if not shutil.which("nmcli"):
        return []
    try:
        output = subprocess.run(
            ["nmcli", "-t", "-f", "BSSID,SIGNAL,SSID", "dev", "wifi", "list"], capture_output=True, text=True, timeout=12
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    networks = []
    for line in output.splitlines():
        match = re.fullmatch(r"((?:[0-9A-Fa-f]{2}\\?:){5}[0-9A-Fa-f]{2}):(\d+):(.*)", line)
        if not match or match[3].endswith("_nomap"):
            continue
        address = match[1].replace("\\", "").lower()
        # Endereço administrado localmente: celular compartilhando internet, que muda de lugar
        if int(address[:2], 16) & 2:
            continue
        networks.append({"macAddress": address, "signalStrength": int(match[2]) // 2 - 100})
    return networks[:30]
