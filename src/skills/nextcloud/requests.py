"""
Reconhece pedidos de tarefas e de agenda, para atendê-los sem passar pelo modelo de IA.
"""

import re
import time
from typing import Any, Callable, Dict, Optional, Tuple

from actions.intent_router import fold
from core.when import WhenError, extract, tidy

Run = Callable[..., str]

_ADD = (
    r"(?:(?:eu )?(?:quero|preciso) )?(?:cri(?:a|e|ar)|adicion(?:a|e|ar)|coloc(?:a|ar)|coloque|bot(?:a|e|ar)|poe|ponha|por|inclu(?:i|a|ir)|registr(?:a|e|ar)|"
    r"salv(?:a|e|ar)|anot(?:a|e|ar)|acrescent(?:a|e|ar)|faz|faca|gera|gere)"
)
_BOOK = r"(?:marc(?:a|ar)|marque|agend(?:a|e|ar))"
_LINK = r"(?:\s*[:,-]\s*|\s+(?:chamad[oa]|com o (?:nome|titulo)(?: de)?|para (?:eu )?|pra (?:eu )?|de |do |da |que )?)"
_TASKS = r"(?:tarefas?|pendencias?|afazeres|to-?dos?)"
_EVENT_NOUNS = r"(?:reuniao|consulta|encontro|aula|prova|entrevista|almoco|jantar|call|chamada|viagem|aniversario|dentista|medico|exame|treino|apresentacao|visita|festa|show|voo)"
# Com "crie" e "adicione", só o que não é também um texto que se pede para escrever, como uma aula ou uma prova
_CREATED = r"(?:reuniao|consulta|encontro|entrevista|call|chamada|dentista|medico|exame)"
_CLOUD = re.compile(r"\s*\b(?:n[oa]|do|pelo|pro|para o) (?:meu )?(?:next ?cloud|nextclaud)\b")
_LIST = re.compile(r"\s*\b(?:na|da) (?:minha )?lista (?:de |do |da )?(?P<list>(?!(?:d[aeo]|tarefas|afazeres|pendencias)\b)[\w-]+)|\s*\b(?:no|do) calendario (?:de |do |da )?(?P<cal>[\w-]+)")

_ADD_TASK = (
    re.compile(rf"(?:{_ADD} )?(?:uma |a |mais uma )?(?:nova )?(?:tarefa|pendencia|afazer|to-?do)\b{_LINK}(?P<title>.+)"),
    re.compile(rf"{_ADD} (?P<title>.+?) (?:n[ao]s?|em|entre as) (?:minhas? )?(?:lista de )?{_TASKS}(?P<tail> .+)?"),
)
_ADD_EVENT = (
    re.compile(rf"(?:{_ADD}|{_BOOK}) (?:um |o |mais um )?(?:novo )?(?:evento|compromisso)\b(?P<com> com)?{_LINK}(?P<title>.+)"),
    re.compile(rf"(?:{_ADD}|{_BOOK}) (?:um |uma |o |a )?(?P<title>.+?) (?:n[ao]|em) (?:minha |meu )?(?:agenda|calendario)(?P<tail> .+)?"),
)
_BOOK_ANY = re.compile(rf"(?:{_BOOK}|{_ADD}(?= (?:um |uma )?{_CREATED}\b)) (?:um |uma |o |a )?(?P<title>.+)")
_DONE = (
    re.compile(rf"(?:conclu(?:i|a|ir)|finaliz(?:a|e|ar|ei)|termin(?:a|e|ar|ei)|complet(?:a|e|ar|ei)|risc(?:a|ar)|risque|ja fiz|fiz|{_BOOK}) (?:a |minha )?tarefa (?:de |do |da )?"
               r"(?P<title>.+?)(?: como (?:feit[ao]|concluid[ao]|pront[ao]|complet[ao]|finalizad[ao]))?"),
    re.compile(rf"{_BOOK} (?P<title>.+?) como (?:feit[ao]|concluid[ao]|pront[ao]|complet[ao]|finalizad[ao])"),
)
_PERIOD = (
    r"(?P<when>(?:\s*\b(?:de|da|do|para|pra|na|no|nos|em|as|pendentes|marcad[oa]s?|agendad[oa]s?|tenho|eu|fazer)\b)*\s*"
    r"(?:\b(?:hoje|depois de amanha|amanha|(?:[nd]?est|[nd]?ess)[ae] (?:semana|mes)|semana|mes|semana que vem|proxima semana|mes que vem|proximo mes|fi(?:m|nal) de semana|"
    r"proximos \w+ dias|(?:proxim[ao] )?(?:segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:[- ]feira)?(?: que vem| da semana que vem)?|"
    r"dia \d{1,2}(?: de \w+)?|\d{1,2}/\d{1,2})\b)?)"
)
_ASK = r"(?:(?:quais|qual|que|o que|mostr(?:a|e|ar)|list(?:a|e|ar)|ver|veja|le|leia|me|sao|e|esta|tem|ha|tenho|eu|algum|alguma|as|os|a|o|minhas?|meus?|todas?|todos?) )*"
_SHOW_TASKS = re.compile(rf"{_ASK}(?:lista de )?{_TASKS}{_PERIOD}|o que (?:eu )?(?:tenho|preciso|falta|ainda tenho) (?:para |pra |de |que )?fazer{_PERIOD.replace("<when>", "<when2>")}")
_SHOW_EVENTS = re.compile(
    rf"{_ASK}(?:n[ao] )?(?:minha |meu )?(?:agenda|compromissos?|eventos?|calendario|reuni(?:ao|oes)){_PERIOD}"
    r"|(?:o que|que) (?:eu )?tenho (?:marcado|agendado|de compromisso)?(?P<rest>.*)|(?:eu )?tenho (?:alguma coisa|algo|algum compromisso)(?: marcad[oa])?(?P<rest2>.*)"
)

# Evento à espera da data: o pedido e até quando vale a resposta
_pending: Optional[Tuple[Dict[str, Any], float]] = None


def answer_pending(text: str, run: Run) -> Optional[str]:
    """Completa o evento anterior se esta mensagem for só a data que faltava."""
    global _pending
    waiting, _pending = _pending, None
    if not waiting or time.monotonic() > waiting[1]:
        return None
    try:
        rest, when = extract(text)
    except WhenError as exc:
        _pending = waiting
        return str(exc)
    return run("nextcloud", **waiting[0], when=text) if when and not rest else None


def _original(match: "re.Match[str]", group: str, text: str) -> str:
    return text[match.start(group):match.end(group)] if match.groupdict().get(group) else ""


def _cut(pattern: "re.Pattern[str]", text: str) -> Tuple[str, Optional["re.Match[str]"]]:
    match = pattern.search(fold(text))
    return (" ".join((text[:match.start()] + " " + text[match.end():]).split()), match) if match else (text, None)


def handle(text: str, run: Run) -> Optional[str]:
    """Atende o pedido, ou devolve None se ele não for sobre tarefas ou agenda."""
    global _pending
    text, cloud = _cut(_CLOUD, " ".join(text.split()).rstrip(" .!?"))
    folded = fold(text)

    for pattern in _DONE:
        match = pattern.fullmatch(folded)
        if match:
            return run("nextcloud", action="complete_task", title=_original(match, "title", text))

    if _SHOW_TASKS.fullmatch(folded):
        return run("nextcloud", action="list_tasks", **_period(_SHOW_TASKS.fullmatch(folded), text))
    shown = _SHOW_EVENTS.fullmatch(folded)
    if shown:
        free = (shown["rest"] or shown["rest2"] or "").strip()
        if not free and (shown["rest"] is None and shown["rest2"] is None):
            return run("nextcloud", action="list_events", **_period(shown, text))
        if free and re.fullmatch(_PERIOD, free) and re.fullmatch(_PERIOD, free)["when"].strip():
            return run("nextcloud", action="list_events", when=free)

    plain, named = _cut(_LIST, text)
    folded = fold(plain)
    extra = {"list": named["list"] or named["cal"]} if named else {}

    for pattern in _ADD_TASK:
        match = pattern.fullmatch(folded)
        if match:
            title = " ".join(filter(None, (_original(match, "title", plain), _original(match, "tail", plain))))
            return run("nextcloud", action="add_task", title=title, **extra)

    for pattern in _ADD_EVENT:
        match = pattern.fullmatch(folded)
        if match:
            title = " ".join(filter(None, (_original(match, "title", plain), _original(match, "tail", plain))))
            return _add_event(("Compromisso com " if match.groupdict().get("com") else "") + title, extra, run)

    match = _BOOK_ANY.fullmatch(folded)
    if match:
        title = _original(match, "title", plain)
        known = re.match(rf"{_EVENT_NOUNS}\b", fold(title))
        try:
            rest, when = extract(title)
        except WhenError as exc:
            return str(exc)
        # "marque a opção 2" não é um compromisso: precisa de uma data ou de um nome conhecido
        if known or cloud or (when and rest):
            return _add_event(title, extra, run)

    saved = re.fullmatch(rf"{_ADD}(?: que)?:? (?P<title>.+)", folded) if cloud else None
    if saved and not re.search(r"\b(?:arquivo|pasta|documento|pdf|foto|imagem)\b", folded):
        return run("nextcloud", action="add_task", title=_original(saved, "title", plain), **extra)
    return None


def _period(match: "re.Match[str]", text: str) -> Dict[str, str]:
    period = match.groupdict().get("when") or match.groupdict().get("when2") or ""
    return {"when": tidy(period)} if re.search(r"hoje|amanha|semana|mes|dias|segunda|terca|quarta|quinta|sexta|sabado|domingo|\d", period) else {}


def _add_event(title: str, extra: Dict[str, Any], run: Run) -> str:
    """Cria o evento; se faltar a data, a próxima mensagem pode trazê-la."""
    global _pending
    try:
        rest, when = extract(title)
    except WhenError as exc:
        return str(exc)
    if rest and not when:
        _pending = ({"action": "add_event", "title": rest, **extra}, time.monotonic() + 120)
    return run("nextcloud", action="add_event", title=title, **extra)
