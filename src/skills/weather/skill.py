import requests
from skills.base import Skill

WMO_CODES = {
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
    71: "Neve fraca",
    80: "Pancadas de chuva fracas",
    81: "Pancadas de chuva moderadas",
    82: "Pancadas de chuva violentas",
    95: "Tempestade com trovoadas",
    96: "Tempestade com granizo leve",
    99: "Tempestade com granizo forte",
}


class WeatherSkill(Skill):
    @property
    def name(self) -> str:
        return "weather"

    @property
    def description(self) -> str:
        return "Consulta a previsão do tempo e condições meteorológicas atuais para qualquer cidade ou localidade."

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "city": {
                    "type": "string",
                    "description": "Nome da cidade para consultar o clima (ex: 'São Paulo', 'Curitiba', 'Rio de Janeiro').",
                }
            },
            "required": ["city"],
        }

    def execute(self, **kwargs) -> str:
        city = kwargs.get("city", "São Paulo")
        try:
            # Obtém coordenadas da cidade via Nominatim
            geo_url = "https://nominatim.openstreetmap.org/search"
            headers = {"User-Agent": "VoiceAssistant/1.0"}
            params = {"q": city.strip(), "format": "json", "limit": 1}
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
            }
            m_resp = requests.get(meteo_url, params=m_params, timeout=10).json()
            curr = m_resp.get("current", {})

            temp = curr.get("temperature_2m")
            sens = curr.get("apparent_temperature")
            hum = curr.get("relative_humidity_2m")
            w_code = curr.get("weather_code", 0)
            cond = WMO_CODES.get(w_code, "Tempo instável")
            wind = curr.get("wind_speed_10m")

            return (
                f"Clima atual em {display_name}: {cond}. "
                f"Temperatura: {temp}°C (sensação térmica de {sens}°C). "
                f"Umidade: {hum}%. Vento: {wind} km/h."
            )
        except Exception as e:
            return f"Erro ao consultar previsão do tempo para {city}: {e}"
