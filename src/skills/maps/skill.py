"""
Skill de Mapas: onde estou, o que há por perto, endereços, rotas e abertura no Google Maps.

Usa serviços gratuitos do OpenStreetMap, sem chave: Nominatim (lugares), Photon (arredores) e OSRM (rotas).
"""

import math
import re
import subprocess
import threading
import time
import urllib.parse
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

import requests

from actions.intent_router import fold
from skills.base import Skill
from skills.maps import location
from skills.maps.location import USER_AGENT, LocationError, Place

# Como as pessoas chamam cada tipo de lugar (sem acentos), a etiqueta do OpenStreetMap e o nome na resposta
CATEGORIES: Tuple[Tuple[str, str, str], ...] = (
    (r"farmacias?|drogarias?", "amenity=pharmacy", "Farmácias"),
    (r"(?:super|hiper)?mercados?|mercadinhos?", "shop=supermarket", "Mercados"),
    (r"padarias?", "shop=bakery", "Padarias"),
    (r"restaurantes?|lugar(?:es)? (?:para|pra) comer", "amenity=restaurant", "Restaurantes"),
    (r"lanchonetes?|fast ?foods?", "amenity=fast_food", "Lanchonetes"),
    (r"cafes?|cafeterias?", "amenity=cafe", "Cafés"),
    (r"bar(?:es)?|botecos?", "amenity=bar", "Bares"),
    (r"postos? de saude|clinicas?|ubs|upas?", "amenity=clinic", "Clínicas e postos de saúde"),
    (r"postos?(?: de (?:gasolina|combustivel))?", "amenity=fuel", "Postos de combustível"),
    (r"hospita(?:l|is)|pronto[ -]socorros?", "amenity=hospital", "Hospitais"),
    (r"dentistas?", "amenity=dentist", "Dentistas"),
    (r"veterinari[oa]s?", "amenity=veterinary", "Veterinários"),
    (r"caixas? eletronicos?", "amenity=atm", "Caixas eletrônicos"),
    (r"bancos?|agencias? bancarias?", "amenity=bank", "Bancos"),
    (r"escolas?|colegios?", "amenity=school", "Escolas"),
    (r"faculdades?|universidades?", "amenity=university", "Universidades"),
    (r"bibliotecas?", "amenity=library", "Bibliotecas"),
    (r"correios?", "amenity=post_office", "Correios"),
    (r"delegacias?|policia", "amenity=police", "Polícia"),
    (r"igrejas?", "amenity=place_of_worship", "Igrejas e templos"),
    (r"cinemas?", "amenity=cinema", "Cinemas"),
    (r"estacionamentos?", "amenity=parking", "Estacionamentos"),
    (r"academias?", "leisure=fitness_centre", "Academias"),
    (r"parques?|pracas?", "leisure=park", "Parques e praças"),
    (r"praias?", "natural=beach", "Praias"),
    (r"hote(?:l|is)|pousadas?", "tourism=hotel", "Hotéis"),
    (r"museus?", "tourism=museum", "Museus"),
    (r"shoppings?(?: centers?)?", "shop=mall", "Shoppings"),
    (r"pet ?shops?", "shop=pet", "Pet shops"),
    (r"oficinas?(?: mecanicas?)?|mecanicos?", "shop=car_repair", "Oficinas"),
    (r"cabeleireir[oa]s?|barbearias?|sal(?:ao|oes) de beleza", "shop=hairdresser", "Cabeleireiros e barbearias"),
    (r"papelarias?", "shop=stationery", "Papelarias"),
    (r"lojas? de informatica", "shop=computer", "Lojas de informática"),
    (r"(?:pontos?|paradas?) de onibus", "highway=bus_stop", "Pontos de ônibus"),
    (r"estac(?:ao|oes)(?: de (?:metro|trem))?|metros?", "railway=station", "Estações"),
)

MODES = {"carro": "car", "pe": "foot", "bicicleta": "bike"}
_MODE_NAMES = {"car": "de carro", "foot": "a pé", "bike": "de bicicleta"}
# Raio de busca em km: amplia só se houver poucos resultados
_RADII = (0.7, 2.5, 10.0)
_SOURCE = "Fonte: OpenStreetMap"
_DAYS = {"Mo": "seg", "Tu": "ter", "We": "qua", "Th": "qui", "Fr": "sex", "Sa": "sáb", "Su": "dom", "PH": "feriados", "off": "fechado"}

_session = requests.Session()
_session.headers.update(USER_AGENT)
_nominatim_lock = threading.Lock()
_last_nominatim = 0.0


def find_category(text: str) -> Optional[Tuple[str, str]]:
    """Etiqueta e nome do tipo de lugar citado, ou None."""
    wanted = re.sub(r"^(?:(?:alguma?s?|uma?s?|os?|as?) )+", "", fold(text).strip())
    return next(((tag, label) for pattern, tag, label in CATEGORIES if re.fullmatch(pattern, wanted)), None)


def _nominatim(path: str, **params: Any) -> Any:
    """Consulta o Nominatim respeitando o limite de uso do serviço, de uma requisição por segundo."""
    global _last_nominatim
    with _nominatim_lock:
        time.sleep(max(0.0, _last_nominatim + 1.05 - time.monotonic()))
        _last_nominatim = time.monotonic()
        response = _session.get(
            f"https://nominatim.openstreetmap.org/{path}", params={"format": "jsonv2", "addressdetails": 1, **params}, timeout=(4, 12)
        )
    response.raise_for_status()
    return response.json()


def _box(place: Place, km: float) -> str:
    """Retângulo ao redor de um ponto, no formato do Nominatim."""
    dlat = km / 111.0
    dlon = dlat / max(0.1, math.cos(math.radians(place.lat)))
    return f"{place.lon - dlon:.5f},{place.lat + dlat:.5f},{place.lon + dlon:.5f},{place.lat - dlat:.5f}"


def distance_km(a: Place, lat: float, lon: float) -> float:
    """Distância em linha reta."""
    lat1, lat2 = math.radians(a.lat), math.radians(lat)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(math.radians(lon - a.lon) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def format_distance(km: float) -> str:
    """Metros até 1 km; depois, quilômetros no formato brasileiro."""
    if km < 0.995:
        return f"{max(10, round(km * 100) * 10)} m"
    return f"{km:.1f}".removesuffix(".0").replace(".", ",") + " km" if km < 100 else f"{km:.0f} km"


def format_duration(seconds: float) -> str:
    """Duração em horas e minutos."""
    hours, minutes = divmod(max(1, round(seconds / 60)), 60)
    return f"{hours} h {minutes} min" if hours and minutes else f"{hours} h" if hours else f"{minutes} min"


def format_hours(text: str) -> str:
    """Traduz o horário de funcionamento do OpenStreetMap."""
    if text.strip() == "24/7":
        return "24 horas"
    return re.sub(r"\b(?:Mo|Tu|We|Th|Fr|Sa|Su|PH|off)\b", lambda m: _DAYS[m[0]], text)[:70]


def format_address(item: Dict[str, Any]) -> str:
    """Endereço curto: rua e número, bairro, cidade e estado."""
    address = item.get("address") or {}
    street = " ".join(filter(None, [address.get("road"), address.get("house_number")]))
    district = address.get("suburb") or address.get("neighbourhood") or address.get("city_district")
    city = address.get("city") or address.get("town") or address.get("village") or address.get("municipality")
    parts = [p for p in (street, district, city, address.get("state")) if p]
    return ", ".join(dict.fromkeys(parts)) or item.get("display_name", "")


class MapsSkill(Skill):
    """
    Lugares, arredores e rotas.
    """

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        """Identificador único da ferramenta."""
        return "maps"

    @property
    def description(self) -> str:
        """Descrição da ferramenta para o LLM."""
        return (
            "Mapas: 'where' diz onde o usuário está, 'nearby' lista lugares próximos, 'find' mostra o endereço de um lugar, "
            "'route' calcula distância e tempo até um destino e 'open' abre a busca ou a rota no Google Maps."
        )

    @property
    def parameters(self) -> dict:
        """Schema dos parâmetros aceitos pela ferramenta."""
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string", "enum": ["where", "nearby", "find", "route", "open"],
                    "description": "O que fazer.",
                },
                "query": {"type": "string", "description": "Lugar ou tipo de lugar (ex: 'farmácia', 'Museu do Ipiranga')."},
                "near": {"type": "string", "description": "Em 'nearby', endereço de referência. Omita para perto do usuário."},
                "origin": {"type": "string", "description": "Em 'route', ponto de partida. Omita para partir do usuário."},
                "destination": {"type": "string", "description": "Em 'route' ou 'open', destino."},
                "mode": {"type": "string", "enum": list(MODES), "description": "Meio de transporte. Padrão: carro."},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """Executa a ação e devolve a resposta pronta para o usuário."""
        action = str(kwargs.get("action") or "find").lower()
        query, near, origin, destination = (str(kwargs.get(k) or "").strip() for k in ("query", "near", "origin", "destination"))
        mode = MODES.get(fold(str(kwargs.get("mode") or "carro")).removeprefix("a ").removeprefix("de "), "car")
        try:
            if action == "where":
                return self._where()
            if action == "nearby":
                return self._nearby(query, near)
            if action == "route":
                return self._route(origin, destination or query, mode)
            if action == "open":
                return self._open(query, origin, destination, mode)
            return self._find(query or destination)
        except LocationError as exc:
            return str(exc)
        except (requests.exceptions.RequestException, KeyError, ValueError):
            return "Erro: o serviço de mapas não respondeu. Tente de novo em instantes."

    @staticmethod
    def geocode(text: str) -> Place:
        """
        Encontra um endereço ou lugar pelo nome, dando preferência aos próximos do usuário.

        Raises:
            LocationError: Lugar não encontrado.
        """
        known = location.known_place()
        bias = {"viewbox": _box(known, 40)} if known else {}
        found = _nominatim("search", q=text, limit=1, **bias) if text else []
        if not found:
            raise LocationError(f"Não encontrei '{text}' no mapa. Tente incluir a cidade.")
        item = found[0]
        address = format_address(item)
        name = item.get("name") or ""
        return Place(address if not name or address.startswith(name) else f"{name}, {address}", float(item["lat"]), float(item["lon"]))

    @staticmethod
    def _reference(text: str) -> Place:
        """Ponto citado pelo usuário ou, sem ele, onde o usuário está."""
        if text and fold(text) not in ("aqui", "mim", "daqui", "minha casa", "casa", "minha localizacao", "onde estou"):
            return MapsSkill.geocode(text)
        place = location.current_place()
        if not place.precise:
            raise LocationError(
                f"Só consegui uma localização aproximada, com margem de {format_distance(place.accuracy / 1000)}. "
                "Informe onde você está com /location <endereço>."
            )
        return place

    @staticmethod
    def _where() -> str:
        saved = location.saved_place()
        if saved:
            return f"Seu local salvo é {saved.name}. Para detectar de novo, use /location auto."
        place = location.current_place()
        item = _nominatim("reverse", lat=place.lat, lon=place.lon, zoom=17 if place.precise else 10)
        margin = format_distance(place.accuracy / 1000)
        if place.precise:
            return f"Você está perto de {format_address(item)} (margem de {margin}, pelas redes Wi-Fi)."
        return (
            f"Só consegui a região: {format_address(item)}, com margem de {margin}. Pode estar errada. "
            "Informe o endereço com /location <endereço>."
        )

    def _nearby(self, query: str, near: str) -> str:
        center = self._reference(near)
        around = f"perto de {center.name}" if near else "perto de você"
        if not query:
            return self._overview(center, around)
        category = find_category(query)
        search, label = (f"[{category[0]}]", category[1]) if category else (query, query[:1].upper() + query[1:])

        places: List[Tuple[float, Dict[str, Any]]] = []
        for radius in _RADII:
            found = _nominatim("search", q=search, limit=40, extratags=1, viewbox=_box(center, radius), bounded=1)
            measured = ((distance_km(center, float(i["lat"]), float(i["lon"])), i) for i in found)
            places = sorted((p for p in measured if p[0] <= radius), key=lambda p: p[0])
            if len(places) >= 4:
                break
        if not places:
            return f"Não encontrei {label.lower()} a até {_RADII[-1]:.0f} km {around}. O mapa pode estar incompleto nessa região."

        lines = []
        for km, item in places[:6]:
            address = item.get("address") or {}
            street = " ".join(filter(None, [address.get("road"), address.get("house_number")]))
            hours = (item.get("extratags") or {}).get("opening_hours")
            details = [item.get("name") or "Sem nome", format_distance(km), street, format_hours(hours) if hours else ""]
            lines.append("- " + " · ".join(d for d in details if d))
        return f"{label} {around}:\n" + "\n".join(lines) + f"\n{_SOURCE}, distâncias em linha reta."

    @staticmethod
    def _overview(center: Place, around: str) -> str:
        """Os lugares mais próximos de cada tipo, em uma única consulta."""
        labels = {tag: label for _, tag, label in CATEGORIES}
        response = _session.get(
            "https://photon.komoot.io/reverse",
            params=[("lat", center.lat), ("lon", center.lon), ("radius", 1.5), ("limit", 50),
                    *(("osm_tag", tag.replace("=", ":")) for tag in labels if tag not in ("highway=bus_stop", "amenity=parking"))],
            timeout=(4, 12),
        )
        response.raise_for_status()
        groups: Dict[str, List[Tuple[float, str]]] = defaultdict(list)
        for feature in response.json().get("features", []):
            data = feature["properties"]
            label = labels.get(f"{data.get('osm_key')}={data.get('osm_value')}")
            if label and data.get("name"):
                lon, lat = feature["geometry"]["coordinates"][:2]
                groups[label].append((distance_km(center, lat, lon), data["name"]))
        if not groups:
            return f"Não encontrei lugares mapeados {around}."
        lines = []
        for label, items in sorted(groups.items(), key=lambda g: min(g[1]))[:9]:
            lines.append(f"- {label}: " + ", ".join(f"{name} ({format_distance(km)})" for km, name in sorted(items)[:2]))
        return f"O que há {around}:\n" + "\n".join(lines) + f"\n{_SOURCE}, distâncias em linha reta."

    def _find(self, query: str) -> str:
        place = self.geocode(query)
        known = location.known_place()
        away = f" Fica a {format_distance(distance_km(known, place.lat, place.lon))} de você, em linha reta." if known and known.precise else ""
        return f"{place.name}.{away}"

    def _route(self, origin: str, destination: str, mode: str) -> str:
        if not destination:
            return "Erro: informe o destino."
        start = self._reference(origin)
        end = self.geocode(destination)
        data = _session.get(
            f"https://routing.openstreetmap.de/routed-{mode}/route/v1/driving/{start.lon},{start.lat};{end.lon},{end.lat}",
            params={"overview": "false"}, timeout=(4, 15),
        ).json()
        if data.get("code") != "Ok":
            return f"Não há rota {_MODE_NAMES[mode]} até {end.name}."
        route = data["routes"][0]
        traffic = ", sem contar o trânsito" if mode == "car" else ""
        return (
            f"De {start.name or 'onde você está'} até {end.name}: {format_distance(route['distance'] / 1000)} {_MODE_NAMES[mode]}, "
            f"cerca de {format_duration(route['duration'])}{traffic}."
        )

    @staticmethod
    def _open(query: str, origin: str, destination: str, mode: str) -> str:
        """Abre o Google Maps no navegador, já com a busca ou a rota."""
        if destination:
            travel = {"car": "driving", "foot": "walking", "bike": "bicycling"}[mode]
            params = {"api": 1, "destination": destination, "travelmode": travel, **({"origin": origin} if origin else {})}
            url = f"https://www.google.com/maps/dir/?{urllib.parse.urlencode(params)}"
        elif query:
            url = f"https://www.google.com/maps/search/?{urllib.parse.urlencode({'api': 1, 'query': query})}"
        else:
            url = "https://www.google.com/maps"
        try:
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            return f"Erro ao abrir o navegador: {exc}"
        subject = f"rota para {destination}" if destination else query
        return f"Google Maps aberto no navegador{f': {subject}' if subject else ''}."
