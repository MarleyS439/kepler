"""
Módulo de Bypass Determinístico ('Zero-LLM' Fast Path).

Reconhece pedidos utilitários frequentes e os resolve direto pela skill correspondente, sem passar
pelo modelo. Numa máquina sem GPU isso troca de 10 a 30 segundos por alguns milissegundos.

Regra de ouro: os padrões precisam casar com a frase INTEIRA. "Que horas são?" é respondida aqui,
mas "que horas são em Tóquio?" segue para o modelo em vez de receber uma resposta errada.
"""

import re
import unicodedata
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from actions import algebra
from actions.calculator import calculate
from actions.intent_router import canonical_name, fold, normalize_input

_MONTHS = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
)
_WEEKDAYS = (
    "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo",
)

# Cortesias e vocativos que não mudam o pedido
_PREFIX_RE = re.compile(
    r"^(?:(?:hey|ei|oi|ol[aá]|ok)?\s*kepler\b[,!.]?\s*|por favor,?\s*|(?:voc[eê] )?(?:pode|poderia|consegue)\s+(?:me\s+)?|"
    r"(?:me )?(?:diga|diz|fala|fale|mostra|mostre)\s+|eu quero(?: que voc[eê])?\s+)+",
    re.IGNORECASE,
)
_SUFFIX_RE = re.compile(r"(?:,?\s*(?:por favor|por gentileza|agora|a[ií]|pra mim|para mim|(?:no|neste|nesse) (?:meu )?(?:pc|computador)))*[\s?!.]*$", re.IGNORECASE)

_DURATION = r"\d+\s*(?:h|horas?|m|min|minutos?|s|seg|segundos?)(?:\s*(?:e\s*)?\d+\s*(?:m|min|minutos?|s|seg|segundos?))?"

# "agora fecha", "então já pode fechar"
_THEN = r"(?:(?:e|ja|agora|entao|depois|pronto|beleza|ok|pode)[ ,]+)*"
_CLOSE = r"(?:fech|encerr|finaliz|mat)(?:a|ar|e)"


class _Request(NamedTuple):
    """Frase reconhecida: o casamento no texto normalizado e o texto como o usuário escreveu."""

    match: "re.Match[str]"
    text: str

    def __getitem__(self, group: Any) -> str:
        return self.match[group] or ""

    def raw(self, group: str) -> str:
        """Trecho com a grafia original (acentos e maiúsculas)."""
        if group not in self.match.re.groupindex or self.match[group] is None:
            return ""
        return self.text[self.match.start(group):self.match.end(group)].strip(" .!?")


def _run(skill: str, **kwargs: Any) -> str:
    from skills.registry import registry

    return str(registry.execute(skill, **kwargs))


# "busca", sozinho: o Kepler pergunta o quê, e a próxima frase (dentro deste tempo) é pesquisada
SEARCH_WAIT_SECONDS = 90.0
_search_until = 0.0


def _what_to_search(_: _Request) -> str:
    global _search_until
    import time

    _search_until = time.monotonic() + SEARCH_WAIT_SECONDS
    return "O que você quer que eu pesquise?"


def _pending_search(text: str, folded: str) -> Optional[str]:
    """A frase que responde ao "o que você quer que eu pesquise?" vira a pesquisa (um "deixa"/"nada" cancela)."""
    global _search_until
    import time

    waiting, _search_until = _search_until, 0.0
    if not waiting or time.monotonic() > waiting or folded.startswith("/"):
        return None
    if re.fullmatch(r"(?:nada|deixa|deixa pra la|esquece|cancela|nao|nenhuma|nenhum)(?: .*)?", folded):
        return "Tudo bem."
    return _run("browser", action="search", query=text.strip(" .!?"))


def _things_to_do(request: _Request) -> str:
    """"O que tem de legal pra fazer em Ferraz de Vasconcelos?": uma pesquisa na web, não o conhecimento do modelo."""
    place = request.raw("place") or request.raw("place2") or request.raw("place3")
    return _run("browser", action="search", query=f"o que fazer em {place}")


def _time(_: _Request) -> str:
    return f"Agora são {datetime.now().strftime('%H:%M')}."


def _date(_: _Request) -> str:
    now = datetime.now()
    return f"Hoje é {_WEEKDAYS[now.weekday()]}, dia {now.day} de {_MONTHS[now.month - 1]} de {now.year}."


def _clear(_: _Request) -> str:
    from ui.live import screen

    screen.clear()
    return "Tela limpa."


def _battery(_: _Request) -> str:
    import psutil

    battery = psutil.sensors_battery()
    if not battery:
        return "Não encontrei bateria neste computador."
    return f"Bateria em {battery.percent:.0f}%, {'carregando' if battery.power_plugged else 'fora da tomada'}."


def _volume_step(req: _Request) -> str:
    up = req["verb"].startswith(("aument", "sob", "sub"))
    if req["to"]:
        return _run("terminal", action="volume", volume_param=f"{req['value']}%")
    return _run("terminal", action="volume", volume_param=f"{'+' if up else '-'}{req['value'] or 10}%")


def _timer(req: _Request) -> str:
    return _run("timer", action="set", duration=req["duration"], label=req.raw("label") or "Timer")


def _remind(req: _Request) -> str:
    """Lembrete sem contagem de tempo: vira tarefa no KTasks ou no Nextcloud, se um deles estiver ligado, ou uma nota local."""
    from config import config
    from skills.ktasks.skill import enabled as ktasks_enabled
    from skills.nextcloud.client import load_account

    note = req.raw("note")
    if ktasks_enabled():
        answer = _run("ktasks", action="add_task", title=note)
        if not answer.startswith("Erro"):
            return answer
        return f"{answer.removeprefix('Erro: ')} Guardei aqui no computador. {_run('memory', action='add', note=note)}"
    if config.OFFLINE_MODE or not load_account():
        return _run("memory", action="add", note=note)
    answer = _run("nextcloud", action="add_task", title=note)
    if answer.startswith("Erro"):
        return f"{answer.removeprefix('Erro: ')} Guardei aqui no computador. {_run('memory', action='add', note=note)}"
    return answer


def _open_app(req: _Request) -> Optional[str]:
    from skills.application.desktop_entries import find_app
    from skills.application.skill import ApplicationsSkill

    name = req["app"].strip()
    # Só age com correspondência exata; nomes ambíguos ("o primeiro resultado") ficam com o modelo
    if name not in ApplicationsSkill.APP_MAP and not find_app(name, fuzzy=False):
        return None
    return _run("application", action="open", application=name)


def _close_app(req: _Request) -> Optional[str]:
    from skills.application.desktop_entries import find_app
    from skills.application.running import find_running
    from skills.application.skill import ApplicationsSkill

    name = req["app"].strip()
    # Entre os programas abertos o nome pode ser aproximado: a fala erra, e a autorização mostra qual é
    if name not in ApplicationsSkill.APP_MAP and not find_app(name, fuzzy=False) and not find_running(name):
        return None
    return _run("application", action="close", application=name)


def _close_last_app(_: _Request) -> Optional[str]:
    """'Agora fecha', sem dizer o quê: vale para o último programa que o assistente abriu."""
    from skills.registry import registry

    name = registry.get("application").last_opened
    return _run("application", action="close", application=name) if name else None


def _screen(req: _Request) -> str:
    from skills.konstela.skill import current_host

    if current_host() is not None and not re.search(r"\b(?:monitor|monitores|desktop|area de trabalho|spectacle|externo)\b", fold(req.text)):
        return _run("konstela", action="read_screen", prompt=req.text)
    return _run("desktop", action="screenshot", prompt=req.text, analyze=True)


def _screenshot(req: _Request) -> str:
    from skills.konstela.skill import current_host

    if current_host() is not None and not re.search(r"\b(?:monitor|monitores|desktop|area de trabalho|spectacle|externo)\b", fold(req.text)):
        return _run("konstela", action="read_screen")
    return _run("desktop", action="screenshot")


def _weather(req: _Request) -> Optional[str]:
    from config import config

    return None if config.OFFLINE_MODE else _run("weather", city=req.raw("city"))


def _is_name(text: str) -> bool:
    """Nomes próprios e endereços têm maiúscula ou número; 'como chegar ao resultado' não."""
    return any(word[0].isupper() or word[0].isdigit() for word in text.split())


def _nearby(req: _Request) -> Optional[str]:
    from skills.maps.skill import find_category

    what, near = req.raw("what"), req.raw("near") or req.raw("near2")
    # Fora dos tipos conhecidos, só vale se a pessoa deixou claro que fala do lugar onde está; "academias no Centro"
    # (sem "perto") só vale com um tipo conhecido, para "arquivos no Downloads" não virar mapa
    # "aqui"/"por aqui" sozinhos são vagos ("tem algo aqui"): só com um tipo de lugar conhecido
    vague = req["here"] in ("aqui", "por aqui")
    if not find_category(what) and (near or not req["here"] or vague):
        return None
    return _run("maps", action="nearby", query=what, near=near)


_SKY_RE = re.compile(r"\b(?:terra|lua|sol|marte|venus|jupiter|saturno|planeta|estrela|galaxia)\b")


def _route(req: _Request) -> Optional[str]:
    origin, destination = req.raw("a"), req.raw("b")
    if not _is_name(destination) or (origin and not _is_name(origin)) or _SKY_RE.search(fold(f"{origin} {destination}")):
        return None
    mode = req["m1"] or req["m2"]
    return _run("maps", action="route", origin=origin, destination=destination, mode=mode.split()[-1] if mode else "carro")


def _find_place(req: _Request) -> Optional[str]:
    name = req.raw("place")
    return _run("maps", action="find", query=name) if _is_name(name) else None


def _inside_last(req: _Request) -> Optional[str]:
    """"E o que tem lá?" logo depois de listar uma pasta que só tem uma subpasta: lista essa subpasta."""
    from skills.filesystem import skill as files

    listing = files.last_listing
    # Só logo depois da listagem: uma pasta listada há meia hora não é o "lá" de agora
    if not listing or time.monotonic() - listing[3] > 300:
        return None
    folder, subfolders, total, _ = listing
    target = subfolders[0] if len(subfolders) == 1 and total == 1 else (folder if req["again"] else None)
    return _run("filesystem", action="list", path=str(target)) if target else None


def _calc(req: _Request) -> Optional[str]:
    result = calculate(req["expr"])
    return f"{req.raw('expr')} = {result}" if result else None


# Conversões comuns, feitas aqui: o modelo pequeno erra a conta ("5 milhas = 1.609 km")
_UNITS: Dict[str, Tuple[str, float, str]] = {}
for _dimension, _items in {
    "comprimento": (("quilometros quilometro km", 1000, "km"), ("metros metro m", 1, "m"), ("centimetros centimetro cm", 0.01, "cm"),
                    ("milimetros milimetro mm", 0.001, "mm"), ("milhas milha mi", 1609.344, "milhas"), ("pes pe ft", 0.3048, "pés"),
                    ("polegadas polegada pol", 0.0254, "polegadas"), ("jardas jarda", 0.9144, "jardas")),
    "massa": (("quilogramas quilograma quilos quilo kg", 1, "kg"), ("gramas grama g", 0.001, "g"), ("libras libra lb lbs", 0.45359237, "libras"),
              ("oncas onca oz", 0.028349523125, "onças"), ("toneladas tonelada t", 1000, "toneladas")),
    "volume": (("litros litro l", 1, "litros"), ("mililitros mililitro ml", 0.001, "ml"), ("galoes galao", 3.785411784, "galões")),
    "velocidade": (("km/h kmh", 1, "km/h"), ("mph", 1.609344, "mph"), ("nos", 1.852, "nós")),
}.items():
    for _names, _factor, _shown in _items:
        for _name in _names.split():
            _UNITS[_name] = (_dimension, _factor, _shown)
_TEMPERATURES = {"celsius": "°C", "c": "°C", "fahrenheit": "°F", "f": "°F", "kelvin": "K", "k": "K"}
_UNIT = "|".join(sorted((re.escape(u) for u in [*_UNITS, *_TEMPERATURES]), key=len, reverse=True))


def _number(value: float) -> str:
    """No formato brasileiro, com até duas casas: 8,05; 1.609,34; 3."""
    text = f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return text.rstrip("0").rstrip(",") if "," in text else text


def _convert(req: _Request) -> Optional[str]:
    amount = float(req["n"].replace(",", "."))
    source, target = req["from"], req["to"]
    if source in _TEMPERATURES or target in _TEMPERATURES:
        if source not in _TEMPERATURES or target not in _TEMPERATURES:
            return None
        a, b = _TEMPERATURES[source], _TEMPERATURES[target]
        celsius = amount if a == "°C" else (amount - 32) * 5 / 9 if a == "°F" else amount - 273.15
        result = celsius if b == "°C" else celsius * 9 / 5 + 32 if b == "°F" else celsius + 273.15
        return f"{_number(amount)} {a} = {_number(result)} {b}"
    (dim_a, factor_a, shown_a), (dim_b, factor_b, shown_b) = _UNITS[source], _UNITS[target]
    if dim_a != dim_b:
        return None
    return f"{_number(amount)} {shown_a} = {_number(amount * factor_a / factor_b)} {shown_b}"


def _skill(name: str, **kwargs: Any) -> Callable[[_Request], str]:
    return lambda _: _run(name, **kwargs)


_Rule = Tuple["re.Pattern[str]", Callable[[_Request], Optional[str]]]


def _rules(*items: Tuple[str, Callable[[_Request], Optional[str]]]) -> List[_Rule]:
    return [(re.compile(pattern), handler) for pattern, handler in items]


_SOUND = r"(?:o |do )?(?:volume|som|audio)"
_PC = r"(?:a |o |do |da |meu |minha |de )*(?:pc|maquina|computador|notebook|sistema|memoria|memoria ram|ram|cpu|processador)"

_MODE = r"de carro|a pe|de bicicleta"
_LOOK_FOR = (
    r"(?:(?:quais|qual|tem|ha|existem?|onde (?:tem|ha|fica|encontro)|ach(?:a|e|ar)|encontr(?:a|e|ar)|procur(?:a|e|ar)|pesquis(?:a|e|ar)|"
    r"busc(?:a|ar)|busque|list(?:a|e|ar)|sao|e|por|alguma?s?|uma?s?|os?|as?) )*"
)

# Avaliadas em ordem sobre o texto normalizado (minúsculo, sem acentos, sem cortesias)
_RULES: List[_Rule] = _rules(
    (r"que horas?(?: sao| e| tem)?|(?:as )?horas?|hora", _time),
    (r"(?:busca|busque|buscar|pesquisa|pesquise|pesquisar|procura|procure|procurar)(?: (?:na|pela) (?:internet|web|rede))?", _what_to_search),
    (r"(?:e )?(?:o que|que|oque) (?:tem|ha|existe) (?:de )?(?:legal|bom|interessante|divertido|bacana)"
     r" (?:pra|para) (?:fazer|visitar|conhecer|passear) (?:em|no|na|nos|nas) (?P<place>.{2,60})"
     r"|(?:e )?(?:o que|que|oque) (?:fazer|visitar|conhecer) (?:em|no|na|nos|nas) (?P<place2>.{2,60})"
     r"|(?:pontos turisticos|passeios|atracoes|lugares (?:legais|para visitar|pra visitar|para conhecer)) (?:em|no|na|de|do|da) (?P<place3>.{2,60})",
     _things_to_do),
    (r"(?:que|qual) (?:e o )?dia (?:e |de )?hoje|(?:qual (?:e )?)?(?:a )?data(?: de)? hoje|que dia e hoje", _date),
    (r"(?:limp(?:e|a|ar) (?:a )?tela|clear screen)", _clear),
    # Som
    (rf"(?:deix[ae] |colo(?:ca|car|que) |pon(?:ha|he) )?(?:no mudo|mudo)|(?:mut(?:a|ar|e)|silenci(?:a|ar|e)|tir(?:a|ar|e)) {_SOUND}",
     _skill("terminal", action="volume", volume_param="mute")),
    (rf"(?:desmut(?:a|ar|e)|reativ(?:a|ar|e)|volt(?:a|ar|e)(?: com)?|tir(?:a|ar|e) do mudo) ?(?:{_SOUND})?",
     _skill("terminal", action="volume", volume_param="unmute")),
    (rf"(?P<verb>aument(?:a|ar|e)|sob(?:e|re)|sub(?:a|ir)|abaix(?:a|ar|e)|baix(?:a|ar|e)|diminu(?:i|ir|a)) {_SOUND}"
     r"(?: (?P<to>para|pra|ate)?(?:em)? ?(?P<value>\d{1,3}) ?(?:%|por cento)?)?", _volume_step),
    (rf"(?:(?:colo(?:ca|car|que)|deix(?:a|ar|e)|ajust(?:a|ar|e)|pon(?:ha|he)) )?{_SOUND} (?:em |para |pra |no |a )?(\d{{1,3}}) ?(?:%|por cento)?",
     lambda m: _run("terminal", action="volume", volume_param=f"{m[1]}%")),
    (rf"(?:qual (?:e )?(?:o )?|quanto (?:esta|ta) )?{_SOUND}(?: atual)?", _skill("terminal", action="volume")),
    # Mídia
    (r"(?:paus(?:a|ar|e)|par(?:a|ar|e)) (?:a musica|o video|o som|a reproducao)|pause|pausa", _skill("media", action="pause")),
    (r"(?:continu(?:a|ar|e)|retom(?:a|ar|e)|despaus(?:a|ar|e)) (?:a musica|o video|a reproducao)|play|da (?:o )?play",
     _skill("media", action="play")),
    (r"(?:(?:to(?:ca|car|que)|pul(?:a|ar|e)|pass(?:a|ar|e)) )?(?:(?:a |para a |pra )?proxima (?:musica|faixa)|(?:a |de |essa )musica)",
     _skill("media", action="next")),
    (r"(?:(?:to(?:ca|car|que)|volt(?:a|ar|e)) )?(?:a |para a |pra )?(?:musica|faixa) anterior", _skill("media", action="previous")),
    # "Que música é essa?" / "O que (é) que tá tocando?" ouvem com o SongRec antes de recorrer aos metadados do player
    (r"o que(?: e| eh)?(?: que)? (?:esta|ta) tocando(?: agora| no pc| aqui)?", _skill("song", action="recognize")),
    # Computador
    (r"(?:(?:quanto|como (?:esta|ta)|qual|nivel|status)(?: tem| e)?(?: o nivel)? ?(?:de |da |a )*)?bateria", _battery),
    (rf"(?:(?:qual (?:e )?)?(?:como (?:esta|ta) )?(?:o )?(?:status|uso|consumo)|como (?:esta|ta)|quanto de) {_PC}", _skill("terminal", action="status")),
    (rf"(?:faca |faz |fazer )?(?:um )?diagnostico(?: completo| geral)? {_PC}|diagnosti(?:que|ca|car) {_PC}", _skill("terminal", action="diagnose")),
    (r"(?:quais|que) (?:processos|programas|apps)(?: mais)? (?:estao )?(?:consom\w*|gast\w*|us\w*)(?: mais)?(?: (?:de )?(?:memoria|ram|cpu|recursos))?",
     _skill("terminal", action="processes")),
    (r"(?:qual (?:e )?)?(?:o )?meu ip(?: local| publico)?", _skill("network", action="info")),
    (r"(?:(?:em )?qual (?:rede )?(?:wi-?fi) (?:eu )?(?:estou|to)(?: conectado)?|status do wi-?fi)", _skill("network", action="wifi")),
    (r"(?:faca |faz |fazer )?(?:um )?teste de ping|test(?:a|ar|e) (?:a |o )?(?:internet|conexao|ping)", _skill("network", action="ping", target="1.1.1.1")),
    (r"(?:quais |list(?:a|ar|e) )(?:as )?portas(?: estao)?(?: abertas| em escuta)?", _skill("ports", action="list")),
    (r"(?:quem|o que|qual processo) (?:esta |ta )?(?:usa(?:ndo)?|na|ocupando) ?(?:a )?porta (\d{1,5})",
     lambda m: _run("ports", action="check", port=m[1])),
    (r"docker ps|(?:quais|list(?:a|ar|e))(?: sao)?(?: os)?(?: meus)? containers?(?: docker)?(?: (?:estao )?(?:rodando|ativos))?",
     _skill("docker", action="ps")),
    (r"docker stats", _skill("docker", action="stats")),
    (r"(?:tir(?:a|ar|e)|faca|faz|da|bat(?:e|a|er)|captur(?:a|ar|e)) (?:(?:um(?:a)? )?(?:print|screenshot|captura(?: de tela)?)(?: d[ao](?: minha)? (?:tela|janela|aba|pagina))?|(?:a|minha) (?:tela|janela|aba|pagina))", _screenshot),
    (r"(?:bloquei(?:a|e)|bloquear|tran(?:ca|car|que)) (?:a )?(?:tela|sessao|o pc|o computador)", _skill("desktop", action="lock")),
    (rf"{_THEN}(?:fech(?:a|ar|e)|{_CLOSE}(?:-?[oa]| (?:ele|ela|isso|isto|(?:o|a|esse|essa|este|esta) (?:app|aplicativo|programa|janela))))", _close_last_app),
    (rf"{_THEN}(?:{_CLOSE}|sa(?:i|ia|ir) d[oae]) (?:o |a |meu |minha )?(?:(?:janela|app|aplicativo|programa|navegador) (?:d[oae] )?)?(?P<app>[a-z0-9][a-z0-9 .+\-]{{1,40}})", _close_app),
    (r"(?:o que|que) (?:tem|esta|ta|aparece)(?: aberto| aparecendo)? n[ao] (?:minha )?tela", _screen),
    (r"(?:e )?(?:o que|oque) (?:e que )?(?:tem|ha|existe) (?:la(?: dentro)?|dentro (?:dela|dele|da pasta)|nela|nele|(?P<again>nessa pasta|nesta pasta))", _inside_last),
    (r"(?:o que|quais pastas) (?:voce )?(?:ja )?estudou", _skill("knowledge", action="list")),
    (r"(?:quais|list(?:a|ar|e)) (?:sao )?(?:os )?(?:monitores|telas)(?: estao)?(?: conectad[oa]s| ligad[oa]s)?", _skill("desktop", action="monitors")),
    (r"(?:par(?:a|ar|e)) (?:o )?container (?P<name>[\w.\-]+)", lambda q: _run("docker", action="stop", container=q.raw("name"))),
    (r"(?:reinici(?:a|ar|e)) (?:o )?container (?P<name>[\w.\-]+)", lambda q: _run("docker", action="restart", container=q.raw("name"))),
    (r"(?:inici(?:a|ar|e)|sob(?:e|ir)|lig(?:a|ar|ue)) (?:o )?container (?P<name>[\w.\-]+)", lambda q: _run("docker", action="start", container=q.raw("name"))),
    (r"(?:abr(?:a|e|ir)|inici(?:a|ar|e)) (?:o |a |um |uma )?(?:app |aplicativo |programa )?(?P<app>[a-z0-9][a-z0-9 .+\-]{1,40})", _open_app),
    # Temporizadores
    (rf"(?:(?:colo(?:ca|car|que)|cri(?:a|ar|e)|inici(?:a|ar|e)|bot(?:a|ar|e)|pon(?:ha|he)|defin(?:a|e|ir)|mar(?:ca|car|que)|quero) )?"
     rf"(?:um |uma )?(?:timer|temporizador|alarme|cronometro) (?:de |para |pra |em )?(?P<duration>{_DURATION})(?: (?:para|pra|do|da|de) (?:o |a )?(?P<label>.{{2,60}}))?",
     _timer),
    (rf"me avis[ae] (?:em|daqui a?|daqui) (?P<duration>{_DURATION})(?: (?:para|pra|de|que|sobre) (?P<label>.{{2,60}}))?", _timer),
    (r"(?:inici(?:a|ar|e) |comec(?:a|ar|e) )?(?:um )?pomodoro", _skill("timer", action="set", duration="25m", label="Pomodoro")),
    (r"(?:status d[oe]s? (?:timers?|temporizador(?:es)?)|quanto (?:tempo )?falta(?: (?:para|pra|pro|no|do) (?:o )?(?:timer|temporizador|alarme|pomodoro))?|meus timers)",
     _skill("timer", action="status")),
    (r"(?:cancel(?:a|ar|e)|par(?:a|ar|e)) (?:o |os |todos os )?(?:timers?|temporizador(?:es)?|alarmes?|pomodoro)", _skill("timer", action="cancel")),
    # Notas. Sem duração explícita ("às 17h", "amanhã") o lembrete é guardado como anotação.
    (rf"(?:me lembr[ae]|lembre-me|lembrar)(?: (?:de|que|do|da))? (?P<label>.{{2,80}}?) (?:em|daqui a?) (?P<duration>{_DURATION})", _timer),
    (r"(?:me lembr[ae]|lembre-me)(?: (?:que|de))?:? (?P<note>.{3,300})", _remind),
    (r"(?:anot[ae](?: ai)?)(?: (?:que|de))?:? (?P<note>(?!.*\b(?:nextcloud|tarefas?|agenda|calendario)\b).{3,300})", lambda q: _run("memory", action="add", note=q.raw("note"))),
    (r"(?:quais (?:sao )?)?(?:list(?:a|ar|e) )?(?:os |as )?(?:meus|minhas) (?:lembretes|notas|anotacoes)", _skill("memory", action="list")),
    # Mapas
    (r"onde (?:e que )?(?:eu )?(?:estou|to)|(?:qual (?:e )?)?(?:a )?minha localizacao(?: atual)?|(?:descubra|veja|ache) onde (?:eu )?estou",
     _skill("maps", action="where")),
    (r"(?:o que|oque) (?:e que )?(?:tem|ha|existe) (?:de bom )?(?:aqui )?(?:por )?(?:perto|aqui)(?: de mim| daqui| aqui)?|"
     r"(?:lugares|locais|estabelecimentos) (?:aqui )?(?:por )?(?:perto|proximos)(?: de mim| daqui)?", _skill("maps", action="nearby")),
    (rf"{_LOOK_FOR}(?P<what>[a-z0-9' -]{{3,40}}?) (?:que (?:fi(?:ca|que)|esteja|esta)m? )?(?:mais )?"
     r"(?:(?P<here>(?:aqui |por )?(?:perto|proxim[oa]s?)(?: de mim| daqui| de onde (?:eu )?estou| aqui)?|por aqui|aqui)"
     r"|(?:perto|proxim[oa]s?) (?:d[aeo]s?|ao?) (?P<near>.{3,80}?)|(?:em|n[oa]s?) (?P<near2>.{3,80}?))"
     r"(?: n[oa] (?:google )?(?:maps?|mapa))?", _nearby),
    (rf"(?:qual (?:e )?)?(?:a )?distancia (?:(?P<m1>{_MODE}) )?(?:(?:de|d[ao]) (?P<a>.{{3,70}}?) )?(?:ate|para)(?: [oa])? (?P<b>.{{3,80}}?)(?: (?P<m2>{_MODE}))?", _route),
    (rf"(?:qual (?:e )?)?(?:a )?distancia (?:(?P<m1>{_MODE}) )?entre (?P<a>.{{3,70}}?) e (?P<b>.{{3,80}}?)(?: (?P<m2>{_MODE}))?", _route),
    (rf"quanto tempo (?:leva |demora )?(?:para (?:ir|chegar) )?(?:(?P<m1>{_MODE}) )?(?:daqui )?(?:(?:de|d[ao]) (?P<a>.{{3,70}}?) )?(?:ate|para)(?: [oa])? (?P<b>.{{3,80}}?)(?: (?P<m2>{_MODE}))?", _route),
    (rf"como (?:eu )?(?:(?:faco|faz) para )?(?:chego|chegar|vou|ir) (?:(?P<m1>{_MODE}) )?(?:em|n[ao]|ao?|ate(?: [oa])?|para(?: [oa])?|pr[ao]) (?P<b>.{{3,80}}?)(?: (?P<m2>{_MODE}))?", _route),
    (r"(?:onde fica|qual (?:e )?o endereco d[aeo])(?: [oa])? (?P<place>.{3,80})", _find_place),
    (r"(?:abr|mostr)(?:a|e|ir|ar) (?:o )?google maps|abr(?:a|e|ir) (?:o )?maps", _skill("maps", action="open")),
    (r"(?:abr|mostr)(?:a|e|ir|ar) (?:a )?rota (?:para|ate)(?: [oa])? (?P<place>.{3,80}?)(?: no (?:google )?maps)?",
     lambda q: _run("maps", action="open", destination=q.raw("place"))),
    (r"(?:(?:abr|mostr|pesquis|procur|busc)(?:a|e|ir|ar|ue) )?(?:por )?(?P<place>.{3,80}?) no (?:google )?maps",
     lambda q: _run("maps", action="open", query=q.raw("place"))),
    # Clima e contas
    (r"(?:como (?:esta|ta|vai estar|fica) (?:o )?|qual (?:e )?(?:a )?|vai chover )?(?:previsao (?:do tempo )?|tempo |clima |temperatura )?"
     r"(?:hoje |amanha )?(?:em|no|na|para) (?P<city>[a-z][a-z \-]{2,40}?)(?: hoje| amanha)?", None),
    (rf"(?:(?:conver(?:ta|te|ter|sao de)|transform(?:a|e|ar)|quanto (?:e|sao|da|fica|vale|valem)|quantos? \w+ (?:tem|ha|da|sao|cabem)(?: em)?) )?"
     rf"(?P<n>\d+(?:[.,]\d+)?) ?(?:graus )?(?P<from>{_UNIT}) (?:para|pra|em) (?:graus )?(?P<to>{_UNIT})", _convert),
    (r"(?:quanto (?:e|da|sao|fica)|calcul(?:a|ar|e)|qual (?:e )?(?:o )?resultado de)?\s*(?P<expr>[\d(].{2,80})", _calc),
)

# O padrão de clima só vale se a frase falar de clima; "em casa" sozinho não é uma consulta
_WEATHER_WORDS = re.compile(r"\b(?:tempo|clima|previsao|temperatura|chover)\b")

_GREETING_RE = re.compile(r"(?:(?:hey|ei|oi|ola|e ai|fala|opa|bom dia|boa tarde|boa noite)(?:,? kepler)?|kepler)[\s!.,?]*")


def handle_deterministic_command(query: str) -> Optional[str]:
    """
    Resolve a solicitação sem o modelo de linguagem, se ela for um comando utilitário conhecido.

    Args:
        query: Entrada de voz ou texto do usuário.

    Returns:
        Optional[str]: Resposta pronta, ou None para seguir ao fluxo de IA.
    """
    query = canonical_name(query)
    from skills.konstela.skill import current_host

    if current_host() is not None:
        if _GREETING_RE.fullmatch(normalize_input(query)):
            return "Olá! Como posso ajudar na sua navegação?"
        text = " ".join(unicodedata.normalize("NFC", query).split())
        text = _SUFFIX_RE.sub("", _PREFIX_RE.sub("", text))
        from skills.konstela import requests as konstela_requests

        return konstela_requests.handle(text, _run)

    if _GREETING_RE.fullmatch(normalize_input(query)):
        return "Sim! Estou aqui. Como posso te ajudar?"

    text = " ".join(unicodedata.normalize("NFC", query).split())
    text = _SUFFIX_RE.sub("", _PREFIX_RE.sub("", text))
    folded = fold(text)

    from config import config

    if config.CODE_MODE:
        answer = algebra.solve(folded)
    else:
        from skills.ktasks import requests as ktasks
        from skills.news import requests as news
        from skills.nextcloud import requests as agenda

        # Com a integração ligada, os pedidos de tarefas vão para o KTasks, a não ser que a frase cite o Nextcloud
        tasks_run = ktasks.router_for(text, _run)
        from skills.eyes import requests as eyes_requests
        from skills.image import requests as image_requests
        from skills.konstela import requests as konstela_requests
        from skills.plot import requests as plot_requests
        from skills.song import requests as song_requests

        answer = (_pending_search(text, folded) or agenda.answer_pending(text, tasks_run) or konstela_requests.handle(text, _run)
                  or eyes_requests.handle(text, _run)
                  or song_requests.handle(text, _run)
                  # Antes das imagens: "desenhe o gráfico de x²" é gráfico, não ilustração
                  or plot_requests.handle(text, _run) or algebra.solve(folded) or image_requests.handle(text, _run)
                  or ktasks.handle(text, _run) or news.handle(text, _run))
    if answer:
        return answer
    for pattern, handler in _RULES:
        match = pattern.fullmatch(folded)
        if not match:
            continue
        if handler is None:
            if not _WEATHER_WORDS.search(folded):
                continue
            handler = _weather
        response = handler(_Request(match, text))
        if response:
            return response
    if config.CODE_MODE:
        return None
    return agenda.handle(text, tasks_run)
