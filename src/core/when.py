"""
Entende datas e horas ditas em português: "amanhã às 15h", "sexta que vem das 10 às 11h", "dia 20 de março".

Tudo por regras. Um modelo de linguagem pequeno erra contas de calendário, e um compromisso no dia errado é
pior do que nenhum.
"""

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable, List, Optional, Tuple

from actions.intent_router import fold

_MONTHS = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()
_WEEKDAYS = "segunda terca quarta quinta sexta sabado domingo".split()
_NUMBERS = {w: i for i, w in enumerate("zero um dois tres quatro cinco seis sete oito nove dez onze doze".split())}
_NUMBERS.update(uma=1, duas=2, quinze=15, vinte=20, trinta=30)
_N = r"(?:\d{1,3}|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + ")"
_HOUR_WORDS = "|".join(sorted((w for w, n in _NUMBERS.items() if 1 <= n <= 12), key=len, reverse=True))

# Horário com o complemento que tira a dúvida: 15h, 15:30, 3 da tarde, três e meia, meio-dia
_CLOCK = (
    rf"(?:(?:\d{{1,2}}(?:\s?(?:h|:)\s?\d{{2}}|\s?h(?:oras?|rs?)?\b)?|{_HOUR_WORDS})(?:\s+e\s+(?:meia|quinze|trinta|\d{{2}}))?"
    r"(?:\s+horas?)?(?:\s+(?:da|de)\s+(?:manha|tarde|noite|madrugada))?|meio[ -]dia(?:\s+e\s+meia)?|meia[ -]noite)"
)
_CERTAIN_CLOCK = r"(?:\d{1,2}(?:h\d{2}|:\d{2}|\s?h(?:oras|rs?)?)(?![\w:])(?:\s+(?:da|de)\s+(?:manha|tarde|noite|madrugada)\b)?|meio[ -]dia(?:\s+e\s+meia)?\b|meia[ -]noite\b)"
_PERIODS = {"madrugada": time(5), "manha": time(9), "tarde": time(15), "noite": time(20)}
_DAY = r"(?:segunda|terca|quarta|quinta|sexta|sabado|domingo)"
_TO = r"(?<!\w)(?:(?:para|pra|em|ate|a partir de|marcad[oa] para)\s+)?(?:(?:o|a|no|na|nest[ae]|ness[ae]|est[ae]|ess[ae])\s+)?"


class WhenError(ValueError):
    """A data ou a hora foi dita, mas não existe ou não é aceita. A mensagem vai para o usuário."""


@dataclass
class When:
    """Momento entendido. Sem 'start', vale o dia inteiro."""

    day: date
    start: Optional[time] = None
    end: Optional[datetime] = None
    said_day: bool = True

    @property
    def begins(self) -> datetime:
        return datetime.combine(self.day, self.start or time())


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBERS[word]


def _clock(text: str) -> time:
    """Converte um horário dito em hora e minuto."""
    if re.match(r"meio[ -]dia", text):
        return time(12, 30 if "meia" in text else 0)
    if re.match(r"meia[ -]noite", text):
        return time(0)
    hour = _number(re.match(rf"\d{{1,2}}|{_HOUR_WORDS}", text)[0])
    minute = re.match(r"\d{1,2}\s?(?:h|:)\s?(\d{2})", text) or re.search(r"\be (meia|quinze|trinta|\d{2})\b", text)
    minutes = 0 if not minute else 30 if minute[1] == "meia" else _number(minute[1])
    period = re.search(r"\b(manha|tarde|noite|madrugada)\b", text)
    if period:
        hour = _with_period(hour, period[1])
    elif 1 <= hour <= 6 and not re.match(r"0\d", text):
        # "às 3" é à tarde: de madrugada a pessoa diz que é
        hour += 12
    if hour == 24:
        hour = 0
    if hour > 23 or minutes > 59:
        raise WhenError(f"O horário '{text}' não existe.")
    return time(hour, minutes)


def _with_period(hour: int, period: str) -> int:
    if period in ("tarde", "noite") and hour < 12:
        return hour + 12
    if hour == 12 and period in ("noite", "madrugada"):
        return 0
    return hour


def _make_date(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:
        raise WhenError(f"O dia {day:02d}/{month:02d}/{year} não existe.") from None


def _add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _next_weekday(today: date, name: str, next_week: bool) -> date:
    target = _WEEKDAYS.index(name)
    if next_week:
        return today - timedelta(days=today.weekday()) + timedelta(days=7 + target)
    return today + timedelta(days=(target - today.weekday()) % 7 or 7)


def _day_of_month(match: "re.Match[str]", today: date) -> date:
    number = 1 if match["d"] == "primeiro" else int(match["d"])
    if match["m"]:
        month = _MONTHS.index(match["m"]) + 1
        if match["y"]:
            return _make_date(int(match["y"]), month, number)
        found = _make_date(today.year, month, number) if (month, number) != (2, 29) else _make_date(today.year + (-today.year % 4), 2, 29)
        return found if found >= today else _make_date(found.year + 1, month, number)
    first = today.replace(day=1)
    if match["next"]:
        first = _add_months(first, 1)
    elif number < today.day:
        first = _add_months(first, 1)
    return _make_date(first.year, first.month, number)


def _numeric_date(match: "re.Match[str]", today: date) -> date:
    day, month, year = int(match["d"]), int(match["m"]), match["y"]
    if not 1 <= month <= 12:
        raise WhenError(f"O dia {day:02d}/{month:02d} não existe.")
    if year:
        return _make_date(int(year) + (2000 if len(year) == 2 else 0), month, day)
    found = _make_date(today.year, month, day)
    return found if found >= today else _make_date(today.year + 1, month, day)


def _in_time(match: "re.Match[str]", today: date) -> date:
    count, unit = _number(match["n"]), match["unit"]
    if unit.startswith("dia"):
        return today + timedelta(days=count)
    return today + timedelta(weeks=count) if unit.startswith("semana") else _add_months(today, count)


_DAY_RULES: Tuple[Tuple["re.Pattern[str]", Callable[["re.Match[str]", date], date]], ...] = tuple((re.compile(p), f) for p, f in (
    (r"\b(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})(?=$|[t\s])", lambda m, t: _make_date(int(m["y"]), int(m["m"]), int(m["d"]))),
    (_TO + r"\bdepois de amanha\b", lambda m, t: t + timedelta(days=2)),
    (_TO + r"\bamanha\b", lambda m, t: t + timedelta(days=1)),
    (_TO + r"\bhoje\b", lambda m, t: t),
    (_TO + r"(?:\bdia\s+)?\b(?P<d>\d{1,2}|primeiro)\s+de\s+(?P<m>" + "|".join(_MONTHS) + r")(?:\s+de\s+(?P<y>\d{4}))?(?P<next>)\b", _day_of_month),
    (_TO + r"(?:\bdia\s+)?\b(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<y>\d{4}|\d{2}))?\b", _numeric_date),
    (_TO + r"\bdia\s+(?P<d>\d{1,2}|primeiro)\b(?P<next>\s+do\s+(?:mes que vem|proximo mes))?(?P<m>)(?P<y>)", _day_of_month),
    (r"\b(?:daqui a?|em|dentro de)\s+(?P<n>" + _N + r")\s+(?P<unit>dias?|semanas?|mes(?:es)?)\b", _in_time),
    (_TO + r"(?:proxim[oa]\s+)?\b(?P<w>" + _DAY + r")(?:[- ]feira)?\s+(?:da semana que vem|da proxima semana)\b", lambda m, t: _next_weekday(t, m["w"], True)),
    # "segunda via" e "quarta parte" são ordem, e não dia: sem outro sinal, o dia precisa terminar o trecho
    (r"(?<!\w)(?:\b(?:para|pra|ate|em|marcad[oa] para)\s+(?:(?:o|a|est[ae]|ess[ae])\s+)?|\bn[oa]\s+|\b(?:nest|ness|est|ess)[ae]\s+)?(?:proxim[oa]\s+)?"
     r"\b(?P<w>" + _DAY + r")(?:[- ]feira\b(?:\s+que vem\b)?|\s+que vem\b|(?=\s*(?:$|[,.;!?\0]|\b(?:as?|de|da|do|no|na|em|com|para|pra|e|ate|das|por|sobre)\b)))",
     lambda m, t: _next_weekday(t, m["w"], False)),
    (_TO + r"\b(?:semana que vem|proxima semana)\b", lambda m, t: _next_weekday(t, "segunda", True)),
    (_TO + r"\b(?:mes que vem|proximo mes)\b", lambda m, t: _add_months(t.replace(day=1), 1)),
    (_TO + r"\b(?:fim de semana|final de semana)\b", lambda m, t: _next_weekday(t, "sabado", False)),
    (_TO + r"\b(?:fim|final) do mes\b", lambda m, t: t.replace(day=calendar.monthrange(t.year, t.month)[1])),
))
_RANGE = re.compile(rf"\b(?:das?|de|entre)\s+(?:as\s+)?(?P<a>{_CLOCK})\s+(?:as|ate(?:\s+as)?|a|e(?:\s+as)?)\s+(?P<b>{_CLOCK})(?![\w:])")
_AT = re.compile(rf"\b(?P<lead>(?:para|pra|ate|a partir d[ae]s?|por volta das?|marcad[oa] para)\s+)?(?P<as>as|a|ao|pelas)\s+(?P<t>{_CLOCK})(?![\w:%])")
_BARE = re.compile(rf"(?:\b(?:para|pra|ate|em)\s+)?(?:t(?=\d))?(?<![\d/])(?P<t>{_CERTAIN_CLOCK})")
_UNTIL = re.compile(rf"\bate\s+(?:as?\s+|o\s+)?(?P<t>{_CERTAIN_CLOCK}|{_CLOCK}(?=\s*(?:$|[,.;!?\0])))")
_DURATION = re.compile(rf"\b(?:por|durante|com duracao de|de)\s+(?P<n>{_N}|meia)\s*(?P<unit>h|horas?|min|minutos?)\b(?P<half>\s+e\s+meia\b)?")
_SOON = re.compile(rf"\b(?:daqui a?|em|dentro de)\s+(?P<n>{_N}|meia)\s*(?P<unit>h|horas?|min|minutos?)\b(?P<half>\s+e\s+meia\b)?")
_PERIOD = re.compile(r"\b(?:de|da|a|pela|na|no periodo da)\s+(?P<p>manha|tarde|noite|madrugada)\b")
_REPEATS = re.compile(r"\b(?:tod[oa]s?\s+(?:(?:o|a|os|as)\s+)?(?:dias?|semanas?|mes|meses|anos?|" + _DAY + r"s?)\b|diariamente|semanalmente|mensalmente)")
_LOOSE_END = re.compile(r"(?:^|\s+)(?:para|pra|de|do|da|no|na|em|as|às|a|à|o|e|ate|até|dia|com|que|[-,:;])$", re.IGNORECASE)
_LOOSE_START = re.compile(r"^(?:para|pra|de|do|da|no|na|em|às|ate|até|que|[-,:;.])\s+", re.IGNORECASE)


def _minutes(match: "re.Match[str]") -> int:
    hours = match["unit"].startswith("h")
    if match["n"] == "meia":
        return 30
    return _number(match["n"]) * (60 if hours else 1) + (30 if hours and match["half"] else 0)


def extract(text: str, now: Optional[datetime] = None) -> Tuple[str, Optional[When]]:
    """
    Separa a data e a hora do restante da frase.

    Returns:
        O texto sem a parte do tempo, e o momento, ou None se a frase não cita nenhum.

    Raises:
        WhenError: A data não existe, ou o pedido é de algo que se repete.
    """
    now = now or datetime.now()
    today = now.date()
    text = " ".join(text.split())
    folded = fold(text)
    if _REPEATS.search(folded):
        raise WhenError("Ainda não crio itens que se repetem. Crie um no Nextcloud ou me peça uma data só.")
    spans: List[Tuple[int, int]] = []

    def take(match: "re.Match[str]") -> "re.Match[str]":
        nonlocal folded
        spans.append(match.span())
        folded = folded[:match.start()] + "\0" * (match.end() - match.start()) + folded[match.end():]
        return match

    start: Optional[time] = None
    end_time: Optional[time] = None
    minutes = 0
    day: Optional[date] = None

    soon = _SOON.search(folded)
    if soon:
        take(soon)
        moment = now + timedelta(minutes=_minutes(soon))
        day, start = moment.date(), moment.time().replace(second=0, microsecond=0)

    found_range = _RANGE.search(folded)
    if found_range and not soon and (re.search(r"\d\s?(?:h|:)|horas|\bd[ae]\s+(?:manha|tarde|noite)|^das", found_range[0]) or re.search(r"meio|meia", found_range[0])):
        take(found_range)
        first, second = found_range["a"], found_range["b"]
        end_time = _clock(second)
        start = _clock(first)
        shared = re.search(r"(?:da|de) (manha|tarde|noite|madrugada)", second)
        if shared and not re.search(r"manha|tarde|noite|madrugada", first):
            # "das 2 às 4 da tarde": o período vale para os dois
            start = start.replace(hour=_with_period(start.hour % 12 if start.hour > 12 else start.hour, shared[1]))
        if start > end_time and start.hour >= 13 and start.hour - 12 < end_time.hour:
            start = start.replace(hour=start.hour - 12)

    for rule, convert in _DAY_RULES:
        if day:
            break
        match = rule.search(folded)
        if match:
            take(match)
            day = convert(match, today)

    if start is None:
        # "comprar as 3 caixas" não é um horário: sem crase nem complemento, ele precisa terminar o trecho
        for match in _AT.finditer(folded):
            sure = (
                re.search(r"\d\s?(?:h|:)|\bhoras?\b|meio|meia|quinze|trinta|manha|tarde|noite|madrugada", match["t"])
                or match["as"] == "pelas" or text[match.start("as")] in "àáÀÁ"
                or (match["as"] == "as" and re.match(r"\s*(?:$|[,.;!?\0])", folded[match.end():]))
            )
            if sure and not (match["as"] in ("a", "ao") and not re.match(r"uma\b|1\s?h|1:|meio|meia", match["t"])):
                start = _clock(match["t"])
                take(match)
                break
        else:
            bare = _BARE.search(folded)
            if bare:
                start = _clock(bare["t"])
                take(bare)

    period = _PERIOD.search(folded)
    if period and (day or start):
        take(period)
        if start is None:
            start = _PERIODS[period["p"]]
        elif start.hour <= 12:
            start = start.replace(hour=_with_period(start.hour, period["p"]))

    if day is None and start is None:
        return text, None
    until = _UNTIL.search(folded) if start and not end_time else None
    if until:
        take(until)
        end_time = _clock(until["t"])
    if start and not end_time:
        duration = _DURATION.search(folded)
        if duration:
            take(duration)
            minutes = _minutes(duration)

    said_day = day is not None
    if day is None:
        # "às 8h", dito às 10h, é amanhã
        day = today if start > now.time() else today + timedelta(days=1)
    when = When(day, start, said_day=said_day)
    if end_time:
        when.end = datetime.combine(day, end_time)
        if when.end <= when.begins:
            when.end += timedelta(days=1)
    elif minutes:
        when.end = when.begins + timedelta(minutes=minutes)

    rest, position = [], 0
    for first_index, last_index in sorted(spans):
        rest.append(text[position:first_index])
        position = last_index
    rest.append(text[position:])
    return tidy(" ".join(part.strip() for part in rest if part.strip())), when


def tidy(text: str) -> str:
    """Tira as preposições que sobraram nas pontas depois de remover a data."""
    text = re.sub(r"\s+([,.;!?])", r"\1", " ".join(text.split())).strip(" ,;.-:")
    while True:
        shorter = _LOOSE_START.sub("", _LOOSE_END.sub("", text)).strip(" ,;.-:")
        if shorter == text:
            return text
        text = shorter


def period_of(text: str, now: Optional[datetime] = None) -> Tuple[date, date, str]:
    """
    Intervalo pedido em uma consulta à agenda: primeiro dia, dia seguinte ao último, e como chamá-lo.

    Raises:
        WhenError: A data citada não existe.
    """
    today = (now or datetime.now()).date()
    folded = fold(text)
    monday = today - timedelta(days=today.weekday())
    if re.search(r"\b(?:semana que vem|proxima semana)\b", folded) and not re.search(rf"\b{_DAY}\b", folded):
        return monday + timedelta(days=7), monday + timedelta(days=14), "na semana que vem"
    if re.search(r"\b(?:fim|final) de semana\b", folded):
        saturday = today if today.weekday() == 5 else monday + timedelta(days=5) if today.weekday() < 5 else today - timedelta(days=1)
        return saturday, saturday + timedelta(days=2), "no fim de semana"
    if re.search(r"\b(?:ess[ae]|est[ae]|nest[ae]|ness[ae]|da|na) semana\b", folded):
        return today, monday + timedelta(days=7), "nesta semana"
    if re.search(r"\b(?:mes que vem|proximo mes)\b", folded):
        first = _add_months(today.replace(day=1), 1)
        return first, _add_months(first, 1), "no mês que vem"
    if re.search(r"\b(?:ess[ae]|est[ae]|nest[ae]|ness[ae]|do|no) mes\b", folded):
        return today, _add_months(today.replace(day=1), 1), "neste mês"
    coming = re.search(rf"\bproximos ({_N}) dias\b", folded)
    if coming:
        count = max(1, _number(coming[1]))
        return today, today + timedelta(days=count), f"nos próximos {count} dias"
    _, when = extract(text, now)
    if when:
        return when.day, when.day + timedelta(days=1), describe_day(when.day, today)
    return today, today + timedelta(days=7), "nos próximos 7 dias"


def describe_day(day: date, today: Optional[date] = None) -> str:
    """Dia por extenso e curto: "hoje", "amanhã", "sexta, 11/12"."""
    today = today or date.today()
    names = {0: "hoje", 1: "amanhã"}
    weekday = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")[day.weekday()]
    stamp = f"{day:%d/%m}" + (f"/{day.year}" if day.year != today.year else "")
    return f"{names[(day - today).days]} ({weekday}, {stamp})" if (day - today).days in names else f"{weekday}, {stamp}"


def describe(when: When, today: Optional[date] = None) -> str:
    """Momento por extenso, para confirmar ao usuário o que foi entendido."""
    text = describe_day(when.day, today)
    if when.start is None:
        return text
    if when.end is None:
        return f"{text} às {when.start:%H:%M}"
    return f"{text}, das {when.start:%H:%M} às {when.end:%H:%M}"
