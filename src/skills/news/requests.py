"""
Reconhece pedidos de notícia, para atendê-los sem passar pelo modelo de IA.
"""

import re
from typing import Callable, Optional

from actions.intent_router import fold
from skills.news.sites import AMBIGUOUS, find_site, find_topic

Run = Callable[..., str]

_NEWS = r"(?:noticias?|manchetes?|noticiarios?)"
_ASK = (
    r"(?!o que (?:e|eh|sao) (?:uma? |as? )?(?:noticia|manchete|noticiario)s?$)(?:(?:ai|quais|qual|que|o que|sao|foram|e|eh|as?|os?|me|de|da|das|dos|eu|quero|queria|gostaria|preciso|saber|ouvir|ver|veja|ler?|leia|"
    r"cont(?:a|e|ar)|fal(?:a|e|ar)|dig(?:a|am)|diz|dizer|mostr(?:a|e|ar)|tra(?:z|ga|zer)|list(?:a|e|ar)|resum(?:a|e|ir|o)|d[ae]|"
    r"pesquis(?:a|e|ar)|busc(?:a|ar)|busque|procur(?:a|e|ar)|ach(?:a|e|ar)|encontr(?:a|e|ar)|pegu?(?:a|e|ar)|tem|ha|teve|existe|alguma?s?|umas?|"
    r"ultimas?|principais|principal|novas?|recentes?|mais|importantes?|maiores|grandes|sobre|quentes?) )*"
)
_WHEN = r"(?:(?: ?,)? (?:de |do |da |para |pra )?(?:hoje|agora|dia|momento|dia de hoje|ultima hora|(?:mais )?(?:recente|importante)s?|principais|na internet|da internet|dessa manha|desta manha))*"
_HEADLINES = re.compile(rf"{_ASK}{_NEWS}{_WHEN}(?: (?:(?:sobre|a respeito|acerca)(?: d?[aeo]s?)?|d[aeo]s?|n[ao]s?|em|envolvendo|relacionadas? a[os]?) (?P<about>.{{2,80}}?))?{_WHEN}")
# "notícias esportivas", "notícias internacionais"
_ADJECTIVE = re.compile(rf"{_ASK}{_NEWS} (?P<about>[a-z]+){_WHEN}")
_HAPPENING = re.compile(
    r"(?:o que|oque|que)(?: e que)? (?:esta |ta |anda |tem )?(?:acontec\w+|rola\w*|de novo|se passa\w*)(?: de (?:novo|importante|bom))?"
    r"(?P<when1> hoje| agora)?(?: (?:pel[ao]|n[ao]) (?P<place>mundo|brasil|pais|politica|economia|tecnologia|esportes?))?(?P<when2> hoje| agora)?"
    r"|(?:quais (?:sao )?as |(?:tem |ha )?(?:alguma )?)novidades? (?:(?:de|do) (?:hoje|dia) )?(?:d|n)[ao] (?P<place2>mundo|brasil|pais|politica|economia|tecnologia)(?: hoje)?"
)
_OPEN = r"(?:(?:quero |queria )?(?:que )?(?:abr(?:a|e|ir|am)|acess(?:a|e|ar)|entr(?:a|e|ar) (?:em|n[ao])|mostr(?:a|e|ar)|coloc(?:a|ar)|vai (?:em|n[ao])|visit(?:a|e|ar)))"
_BROWSER = r"(?: (?:no|pelo|em) (?:meu )?(?:navegador|browser|firefox|chrome|chromium))?"
_ANY_SITE = re.compile(
    rf"{_OPEN} (?:(?:um|uma|o|a|algum|alguma|qualquer|os|uns) )*(?:site|portal|pagina|jornal|saite|sites)(?: qualquer)? (?:de|com|das?) (?:ultimas )?(?:{_NEWS}|jornal|jornalismo)"
    rf"(?: (?:de|do|da|sobre) (?P<topic>[a-z ]{{3,30}}?))?(?: qualquer)?(?: de hoje)?{_BROWSER}"
)
_NAMED_SITE = re.compile(rf"{_OPEN} (?:(?:o|a|um|uma) )?(?P<hint>(?:site|portal|pagina|jornal|revista|noticias)(?: de noticias)? (?:d[aeo] )?)?(?P<site>[a-z0-9][a-z0-9 .!]{{0,30}}?){_BROWSER}")

_NUMBERS = {
    "primeir": 1, "segund": 2, "terceir": 3, "quart": 4, "quint": 5, "sext": 6, "setim": 7, "oitav": 8, "non": 9, "decim": 10,
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
}
_WHICH = (
    r"(?:(?:a |essa |esta )?(?P<ordinal>primeir|segund|terceir|quart|quint|sext|setim|oitav|non|decim|ultim)a(?: (?:noticia|manchete|materia|delas|da lista))?"
    r"|(?:a )?(?:noticia |manchete |materia )?(?:(?:de )?numero |n[o°º]? ?)?(?P<number>\d{1,2}|um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez)"
    r"|(?P<this>(?:essa|esta|a) (?:noticia|manchete|materia)|ela))"
)
_OPEN_ITEM = re.compile(rf"{_OPEN} {_WHICH}{_BROWSER}")
_READ_ITEM = re.compile(
    r"(?:(?:me |eu |quero |queria |pode |saber |ouvir )*(?:cont(?:a|e|ar)|fal(?:a|e|ar)|expli(?:ca|que|car)|detalh(?:a|e|ar)|le|leia|ler|resum(?:a|e|ir)|aprofund(?:a|e|ar)|diga|diz|saber)? ?)?"
    rf"(?:(?:um pouco )?mais )?(?:detalhes )?(?:(?:sobre|d|n)(?= ?[ae])\s?)?{_WHICH}"
)
_MORE = re.compile(r"(?:(?:me |quero |tem |ha |diga |mostre |mostra |conta |e |quais )*)(?:mais|outras|as proximas|proximas)(?: (?:noticias|manchetes|algumas?|delas))?(?: noticias)?")

# Um número solto pode ser a resposta a outra pergunta
_NUMBER_ONLY = r"\w+"


def _skill():
    from skills.registry import registry

    return registry.get("news")


def _index(match: "re.Match[str]") -> Optional[int]:
    if match["ordinal"]:
        return -1 if match["ordinal"] == "ultim" else _NUMBERS[match["ordinal"]]
    if match["number"]:
        return int(match["number"]) if match["number"].isdigit() else _NUMBERS[match["number"]]
    return None


def _follow_up(folded: str, run: Run) -> Optional[str]:
    """'Abre a segunda', 'fala mais sobre a terceira' e 'mais notícias' só valem logo depois de uma lista."""
    skill = _skill()
    if not skill or not skill.recent():
        return None
    # Depois de ler uma matéria, "conta mais" é sobre ela, e o modelo responde com o que foi lido
    if _MORE.fullmatch(folded) and (not skill.last_index or re.search(r"noticia|manchete|outras|proximas", folded)):
        return run("news", action="more")
    for pattern, action in ((_OPEN_ITEM, "open"), (_READ_ITEM, "read")):
        match = pattern.fullmatch(folded)
        if match and not re.fullmatch(_NUMBER_ONLY, folded):
            return run("news", action=action, index=_index(match) or skill.last_index or 0)
    return None


def handle(text: str, run: Run) -> Optional[str]:
    """Atende o pedido se for de notícias, ou devolve None."""
    folded = fold(text)
    answer = _follow_up(folded, run)
    if answer:
        return answer

    match = _ANY_SITE.fullmatch(folded)
    if match:
        about = (match["topic"] or "").strip()
        named = find_site(about) if about else None
        return run("news", action="open", **({"site": named[0]} if named else {"topic": find_topic(about) or "geral"}))
    match = _NAMED_SITE.fullmatch(folded)
    if match:
        named = find_site(match["site"])
        if named and (match["hint"] or match["site"] not in AMBIGUOUS):
            return run("news", action="open", site=named[0])

    match = _HAPPENING.fullmatch(folded)
    if match and any(match[group] for group in ("when1", "when2", "place", "place2")):
        place = match["place"] or match["place2"] or "geral"
        return run("news", action="headlines", **({"topic": find_topic(place)} if find_topic(place) else {"query": place}))

    match = _HEADLINES.fullmatch(folded)
    if match:
        if not match["about"]:
            return run("news", action="headlines", topic="geral")
        about = match["about"].strip()
        # A grafia original ajuda a busca; fold preserva o tamanho do texto
        original = text[match.start("about"):match.end("about")].strip(" .!?")
        return _about(about, original, run)
    match = _ADJECTIVE.fullmatch(folded)
    if match and find_topic(match["about"]):
        return run("news", action="headlines", topic=find_topic(match["about"]))
    return None


# "e abre o navegador", "e o clima de amanhã": há outro pedido junto, e quem separa é o modelo
_COMPOUND = re.compile(r"\b(?:e|depois) (?:me |depois |tambem )?(?:abr|salv|cri|mand|envi|anot|escrev|coloc|o clima|a previsao|o tempo)\w*|\b(?:arquivo|pasta|ontem|semana passada|mes passado|ano passado)\b")


def _about(about: str, original: str, run: Run) -> Optional[str]:
    if _COMPOUND.search(about):
        return None
    topic = find_topic(about)
    if topic:
        return run("news", action="headlines", topic=topic)
    site = find_site(about)
    if site and about not in AMBIGUOUS:
        return run("news", action="headlines", site=site[0])
    return run("news", action="headlines", query=original)
