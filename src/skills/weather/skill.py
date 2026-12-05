"""
Skill de Consulta Meteorológica e Clima em Tempo Real.

Utiliza a API pública do Open-Meteo combinada com o serviço de geocodificação Nominatim
(OpenStreetMap) para trazer temperatura, sensação térmica, umidade, vento e condições climáticas.
"""

from datetime import date
from typing import Any, Dict
import requests
from skills.base import Skill
from skills.maps import location

# Mapeamento oficial dos códigos WMO de condição meteorológica
WMO_CODES: Dict[int, str] = {
    0: "Céu limpo",
    1: "Predominantemente limpo",
    2: "Parcialmente nublado",
    3: "Encoberto",
    45: "Nevoeiro",
    48: "Nevoeiro com geada",
    51: "Garoa leve",
    53: "Garoa moderada",
    55: "Garoa densa",
    61: "Chuva fraca",
    63: "Chuva moderada",
    65: "Chuva forte",
    56: "Garoa congelante leve",
    57: "Garoa congelante densa",
    66: "Chuva congelante fraca",
    67: "Chuva congelante forte",
    71: "Neve fraca",
    73: "Neve moderada",
    75: "Neve forte",
    77: "Grãos de neve",
    80: "Pancadas de chuva fracas",
    81: "Pancadas de chuva moderadas",
    82: "Pancadas de chuva violentas",
    85: "Pancadas de neve fracas",
    86: "Pancadas de neve fortes",
    95: "Tempestade com trovoadas",
    96: "Tempestade com granizo leve",
    99: "Tempestade com granizo forte",
}


class WeatherSkill(Skill):
    """
    Controlador de consultas de previsão do tempo e telemetria climática.
    """

    # O resultado já é um texto pronto, com o tempo agora e a previsão; reescrevê-lo custaria uma rodada do modelo
    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'weather'
        """
        return "weather"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para consulta de tempo e clima de cidades.
        """
        return "Consulta a previsão do tempo e condições meteorológicas atuais para qualquer cidade ou localidade."

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com o campo obrigatório 'city'.
        """
        return {
            "type": "object",
            "properties": {
                "city": {
                    "type": "string",
                    "description": "Nome da cidade para consultar o clima (ex: 'Curitiba'). Vazio usa o local salvo do usuário.",
                }
            },
            "required": [],
        }

    @staticmethod
    def _format_forecast(daily: Dict[str, Any]) -> str:
        """Resume a previsão diária (hoje e próximos dias) em uma linha por dia."""
        weekdays = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")
        lines = []
        for i, day in enumerate(daily.get("time", [])):
            label = ("Hoje", "Amanhã")[i] if i < 2 else weekdays[date.fromisoformat(day).weekday()]
            condition = WMO_CODES.get(daily["weather_code"][i], "condição variável").lower()
            lines.append(
                f"- {label}: {condition}, mínima de {daily['temperature_2m_min'][i]}°C e máxima de "
                f"{daily['temperature_2m_max'][i]}°C, {daily['precipitation_probability_max'][i]}% de chance de chuva"
            )
        return "\n" + "\n".join(lines) if lines else ""

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a busca de clima via coordenadas geográficas e API do Open-Meteo.

        Args:
            **kwargs: Dicionário contendo a chave 'city'.

        Returns:
            str: Texto formatado com as condições atuais ou mensagem de falha.
        """
        city = str(kwargs.get("city") or "").strip()
        try:
            place = None if city else location.saved_place()
            if place:
                # Sem cidade no pedido, vale o local salvo: as coordenadas dispensam a busca do nome
                lat, lon, display_name = place.lat, place.lon, place.name.split(",")[0]
            else:
                city = city or "São Paulo"
                # Obtém coordenadas da cidade via Nominatim
                geo_url = "https://nominatim.openstreetmap.org/search"
                headers = {"User-Agent": "VoiceAssistant/1.0"}
                params = {"q": city, "format": "json", "limit": 1}
                resp = requests.get(geo_url, params=params, headers=headers, timeout=10)
                data = resp.json()
                if not data:
                    return f"Não foi possível encontrar a localização para a cidade '{city}'."

                lat = float(data[0]["lat"])
                lon = float(data[0]["lon"])
                display_name = data[0].get("display_name", city).split(",")[0]

            # Consulta Open-Meteo
            meteo_url = "https://api.open-meteo.com/v1/forecast"
            m_params = {
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "forecast_days": 4,
                "timezone": "auto",
            }
            m_resp = requests.get(meteo_url, params=m_params, timeout=10)
            m_resp.raise_for_status()
            forecast = m_resp.json()
            current = forecast.get("current", {})

            temp = current.get("temperature_2m", "N/A")
            apparent = current.get("apparent_temperature", "N/A")
            humidity = current.get("relative_humidity_2m", "N/A")
            wind = current.get("wind_speed_10m", "N/A")
            code = current.get("weather_code", 0)
            condition = WMO_CODES.get(code, "Condição desconhecida")

            return (
                f"Clima atual em {display_name}: {condition}. "
                f"Temperatura: {temp}°C (sensação térmica de {apparent}°C). "
                f"Umidade: {humidity}%. Vento: {wind} km/h."
                + self._format_forecast(forecast.get("daily", {}))
            )
        except requests.exceptions.RequestException as e:
            return f"Erro ao consultar clima: Falha de conexão ({e})."
        except Exception as e:
            return f"Erro ao processar dados meteorológicos: {e}"
