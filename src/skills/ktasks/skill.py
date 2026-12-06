"""
Integração com o KTasks: tarefas, rotina e agenda do dia num só lugar. O diário fica de fora.

Lê o banco do KTasks só para consulta e cria tarefas pelo próprio app (ktasks --add), que cuida da sincronização.
Liga e desliga com /ktasks; desligada, a habilidade some da lista de ferramentas do modelo.
"""

import shutil
import subprocess
import time as clock
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from config import config
from core.when import When, WhenError, describe, describe_day, period_of
from skills.base import Skill
from skills.document.finder import similarity
from skills.ktasks import store
from skills.ktasks.store import KTasksError

DISABLED = "A integração com o KTasks está desligada. Ligue com /ktasks on."
MAX_SHOWN = 12
# Quanto esperar o KTasks gravar a tarefa nova antes de desistir de confirmar
CONFIRM_SECONDS = 5.0


def enabled() -> bool:
    return config.KTASKS


class KTasksSkill(Skill):
    """Tarefas, rotina e agenda do KTasks."""

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        return "ktasks"

    @property
    def description(self) -> str:
        return "Mostra o dia (rotina, tarefas e agenda), lista e cria tarefas e abre o KTasks, o gerenciador de tarefas do usuário."

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["day", "list_tasks", "list_routine", "add_task", "complete_task", "open"], "description": "Ação."},
                "title": {"type": "string", "description": "Nome da tarefa, sem a data."},
                "when": {"type": "string", "description": "Data com as palavras do usuário, sem converter. Ex: 'amanhã às 9h', 'semana que vem'."},
                "list": {"type": "string", "description": "Nome da lista do KTasks, só se o usuário citar."},
            },
            "required": ["action"],
        }

    def available(self) -> bool:
        return enabled()

    @property
    def unavailable_reason(self) -> str:
        return DISABLED

    def execute(self, **kwargs: Any) -> str:
        actions: Dict[str, Callable[[str, str, str], str]] = {
            "day": self._day, "list_tasks": self._list_tasks, "list_routine": self._list_routine,
            "add_task": self._add_task, "complete_task": self._complete_task, "open": self._open,
        }
        action = actions.get(str(kwargs.get("action") or ""))
        if not action:
            return "Erro: ação do KTasks não reconhecida."
        if not enabled():
            return DISABLED
        title, moment, wanted = (" ".join(str(kwargs.get(key) or "").split()) for key in ("title", "when", "list"))
        try:
            return action(title[:300], moment[:200], wanted[:80])
        except (KTasksError, WhenError) as exc:
            return f"Erro: {exc}"

    # ---- consultar

    def _day(self, title: str, moment: str, _: str) -> str:
        """Rotina, tarefas e compromissos do período, num só resumo. A rotina só entra quando é um dia."""
        today = date.today()
        if moment or title:
            first, last, label = period_of(moment or title)
        else:
            first, last, label = today, today + timedelta(days=1), describe_day(today)
        single = last - first == timedelta(days=1)
        now = datetime.now()
        is_today = single and first == today
        sections: List[str] = []

        blocks = store.routine(first) if single else []
        if blocks:
            done = sum(b.status == store.ROUTINE_DONE for b in blocks)
            lines = [f"• {_block(b, now if is_today else None)}" for b in blocks]
            progress = f" · {done} de {len(blocks)} feitos" if first <= today else ""
            sections.append(f"{_title('Rotina')}{progress}\n" + "\n".join(lines))

        tasks = [t for t in store.open_tasks() if t.day and t.day < last and (t.day >= first or first <= today)]
        if tasks:
            sections.append(f"{_title('Tarefas')}\n" + _task_lines(tasks, today, show_day=not single))

        agenda = store.events(first, last)
        if agenda:
            lines = [f"• {'' if single else describe_day(e.start.date()) + ', '}{_hour(e)}: {e.title}" for e in agenda[:MAX_SHOWN]]
            sections.append(f"{_title('Agenda')}\n" + "\n".join(lines))

        if not sections:
            return f"Nada no KTasks {label}: nenhuma rotina, tarefa ou compromisso." + (" Dia livre!" if single else "")
        summary = _summary(label, blocks, tasks, agenda, today)
        focus = _focus(blocks, agenda, now) if is_today else \
            f"Começa às {blocks[0].start:%H:%M} ({blocks[0].title}) e vai até as {max(b.end for b in blocks):%H:%M}." if blocks and first > today else ""
        text = "\n".join(part for part in (summary, focus) if part) + "\n\n" + "\n\n".join(sections)
        _show_card(text, label, summary, focus, blocks, tasks, agenda, today, now if is_today else None, single, first)
        return text

    def _list_tasks(self, title: str, moment: str, wanted: str) -> str:
        list_name = self._list(wanted) if wanted else ""
        tasks = store.open_tasks(list_name)
        label = f" na lista {list_name}" if list_name else ""
        if moment or title:
            first, last, period = period_of(moment or title)
            today = date.today()
            # As atrasadas também são para agora
            tasks = [t for t in tasks if t.day and t.day < last and (t.day >= first or first <= today)]
            label += f" {period}"
        if not tasks:
            return f"Você não tem tarefas pendentes no KTasks{label}."
        return f"Suas tarefas pendentes no KTasks{label}:\n" + _task_lines(tasks, date.today())

    def _list_routine(self, title: str, moment: str, _: str) -> str:
        first, last, label = period_of(moment or title)
        if last - first != timedelta(days=1):
            first, label = date.today(), "hoje"
        blocks = store.routine(first)
        if not blocks:
            return f"Sua rotina no KTasks não tem nada {label}."
        done = sum(b.status == store.ROUTINE_DONE for b in blocks)
        head = f"Sua rotina {label}" + (f", {done} de {len(blocks)} feitos" if first <= date.today() else "")
        return f"{head}:\n" + "\n".join(f"• {_block(b)}" for b in blocks)

    def _list(self, wanted: str) -> str:
        """Nome exato da lista citada. Raises KTasksError se não existir."""
        names = store.lists()
        if not names:
            raise KTasksError("O KTasks ainda não tem listas.")
        score, found = max(((similarity(wanted, name), name) for name in names), key=lambda pair: pair[0])
        if score < 0.75:
            raise KTasksError(f"Não achei a lista '{wanted}' no KTasks. Existem: {', '.join(names)}.")
        return found

    # ---- criar

    def _add_task(self, title: str, moment: str, wanted: str) -> str:
        from skills.nextcloud.skill import NextcloudSkill

        program = shutil.which("ktasks")
        if not program:
            return "Erro: não achei o programa do KTasks (ktasks) para criar a tarefa."
        try:
            name, when = NextcloudSkill._understand(title, moment)
            text = name and _ktasks_input(name, when)
        except WhenError:
            # Repetições ("toda segunda às 7h") o KTasks entende sozinho
            name, when, text = title, None, " ".join(filter(None, (title, moment)))
        if not name:
            return "Qual é a tarefa?"
        text = text[:1].upper() + text[1:]
        if wanted:
            list_name = self._list(wanted)
            if " " in list_name:
                return f"O KTasks só recebe listas de uma palavra por fora, e \"{list_name}\" tem mais. Crie sem a lista ou mude o nome dela."
            text += f" @{list_name}"

        before = store.newest_task_id()
        # Com o KTasks aberto, o comando só repassa a tarefa e sai; fechado, ele abre o app na bandeja e continua rodando
        subprocess.Popen([program, "--add", text], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        deadline = clock.monotonic() + CONFIRM_SECONDS
        while clock.monotonic() < deadline:
            created = store.task_after(before)
            if created:
                return _created(created)
            clock.sleep(0.25)
        return f"Mandei \"{name}\" para o KTasks, mas ele ainda não confirmou. Confira no app."

    # ---- concluir e abrir

    def _complete_task(self, title: str, _moment: str, _list: str) -> str:
        found = ""
        if title:
            ranked = sorted(((similarity(title, t.title), t) for t in store.open_tasks()), key=lambda pair: pair[0], reverse=True)
            if ranked and ranked[0][0] >= 0.75:
                found = f" \"{ranked[0][1].title}\""
        # O KTasks só aceita tarefas novas de fora; mexer no banco com ele aberto estragaria a sincronização
        return (f"Ainda não consigo concluir tarefas no KTasks: ele só recebe tarefas novas de outros programas. "
                f"Marque{found or ' a tarefa'} no próprio app. Para abrir, diga \"abrir o KTasks\".")

    def _open(self, *_: str) -> str:
        program = shutil.which("ktasks")
        if not program:
            return "Erro: não achei o programa do KTasks (ktasks)."
        subprocess.Popen([program], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return "Abrindo o KTasks."


def _title(text: str) -> str:
    """Título de seção: em negrito na janela, que mostra Markdown; simples no terminal e na voz."""
    return f"**{text}**" if config.RICH_REPLIES else text


def _ktasks_input(name: str, when: Optional[When]) -> str:
    """Texto para o KTasks com a data já resolvida (AAAA-MM-DD HH:MM), para ele entender o mesmo que o Kepler."""
    if not when:
        return name
    return f"{name} {when.day.isoformat()}" + (f" {when.start:%H:%M}" if when.start else "")


def _created(task: store.Task) -> str:
    due = ""
    if task.due:
        due = f", para {describe(When(task.due.date(), None if task.all_day else task.due.time()))}"
    repeat = ", repetindo" if task.repeats else ""
    where = f" (lista {task.list_name})" if task.list_name else ""
    late = " Atenção: esse horário já passou." if task.due and not task.all_day and task.due < datetime.now() else ""
    return f"Tarefa criada no KTasks: {task.title}{due}{repeat}{where}.{late}"


def _state(block: store.Block, now: Optional[datetime]) -> str:
    """Situação de um bloco da rotina: done, skipped, now, passed, ou upcoming (ainda vem, ou outro dia)."""
    if block.status == store.ROUTINE_DONE:
        return "done"
    if block.status == store.ROUTINE_SKIPPED:
        return "skipped"
    if now and block.start <= now.time() < block.end:
        return "now"
    if now and block.end <= now.time():
        return "passed"
    return "upcoming"


def _show_card(text: str, label: str, summary: str, focus: str, blocks: List[store.Block], tasks: List[store.Task],
               agenda: List[store.Event], today: date, now: Optional[datetime], single: bool, first: date) -> None:
    """
    Na janela, o resumo vira um cartão: progresso da rotina e uma linha do tempo com cores pela situação.
    'text' é a resposta em texto; a janela mostra o cartão no lugar dela (a fala e o histórico seguem com o texto).
    """
    from ui import events

    if not events.active():
        return
    items: List[Dict[str, str]] = []
    for block in blocks:
        state = _state(block, now)
        note = {"done": "feito", "skipped": "pulado", "now": f"agora, até {block.end:%H:%M}", "passed": "passou"}.get(state, "")
        items.append({"section": "Rotina", "time": f"{block.start:%H:%M}–{block.end:%H:%M}", "title": block.title,
                      "state": state, "detail": note})
    for task in tasks[:MAX_SHOWN]:
        late = bool(task.day and task.day < today)
        notes = ["atrasada"] if late else []
        if task.due and (not single or task.day != today):
            notes.append(describe(When(task.due.date(), None if task.all_day else task.due.time())))
        high = store.importance(task) == 3
        if high:
            notes.append("prioridade alta")
        items.append({"section": "Tarefas", "time": "" if task.all_day or not task.due else f"{task.due:%H:%M}",
                      "title": task.title, "state": "late" if late else "high" if high else "task", "detail": " · ".join(notes)})
    for event in agenda[:MAX_SHOWN]:
        when = _hour(event) if single else f"{describe_day(event.start.date())}, {_hour(event)}"
        items.append({"section": "Agenda", "time": when, "title": event.title, "state": "event", "detail": ""})
    done = sum(b.status == store.ROUTINE_DONE for b in blocks)
    title = label[0].upper() + label[1:]
    events.emit("agenda", text=text, title=title, summary=summary.split(": ", 1)[-1].rstrip("."), focus=focus,
                done=done, total=len(blocks) if first <= today else 0, items=items)


def _block(block: store.Block, now: Optional[datetime] = None) -> str:
    """Um bloco da rotina; com 'now' (hoje), marca o que está acontecendo e o que passou sem ser feito."""
    mark = {store.ROUTINE_DONE: " ✓ feito", store.ROUTINE_SKIPPED: " · pulado"}.get(block.status, "")
    if not mark and now:
        if block.start <= now.time() < block.end:
            mark = " ← agora"
        elif block.end <= now.time():
            mark = " · passou"
    return f"{block.start:%H:%M}–{block.end:%H:%M} {block.title}{mark}"


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _summary(label: str, blocks: List[store.Block], tasks: List[store.Task], agenda: List[store.Event], today: date) -> str:
    """Uma linha com o tamanho do dia: quantos blocos, tarefas (e atrasadas) e compromissos."""
    parts = []
    if blocks:
        parts.append(_count(len(blocks), "bloco de rotina", "blocos de rotina"))
    if tasks:
        late = sum(bool(t.day and t.day < today) for t in tasks)
        parts.append(_count(len(tasks), "tarefa", "tarefas") + (f" ({_count(late, 'atrasada', 'atrasadas')})" if late else ""))
    if agenda:
        parts.append(_count(len(agenda), "compromisso", "compromissos"))
    joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " e " + parts[-1]
    return f"{label[0].upper()}{label[1:]} no KTasks: {joined}."


def _until(moment: datetime, now: datetime) -> str:
    minutes = max(1, round((moment - now).total_seconds() / 60))
    if minutes < 60:
        return f"daqui a {minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"daqui a {hours} h" + (f" e {rest} min" if rest and hours < 4 else "")


def _focus(blocks: List[store.Block], agenda: List[store.Event], now: datetime) -> str:
    """O que está acontecendo agora, ou o próximo bloco ou compromisso, com quanto falta."""
    today = now.date()
    current = next((b for b in blocks if b.status == 0 and b.start <= now.time() < b.end), None)
    if current:
        return f"Agora: {current.title}, até {current.end:%H:%M}."
    upcoming = [(datetime.combine(today, b.start), b.title) for b in blocks if b.status == 0 and b.start > now.time()]
    upcoming += [(e.start.replace(tzinfo=None), e.title) for e in agenda if not e.all_day and e.start.replace(tzinfo=None) > now]
    if not upcoming:
        return "Não há mais nada com horário hoje."
    moment, title = min(upcoming)
    return f"Próximo: {title}, às {moment:%H:%M} ({_until(moment, now)})."


def _hour(event: store.Event) -> str:
    if event.all_day:
        return "dia inteiro"
    return f"{event.start:%H:%M}" + (f" às {event.end:%H:%M}" if event.end and event.end != event.start else "")


def _task_lines(tasks: List[store.Task], today: date, show_day: bool = True) -> str:
    lines = []
    for task in tasks[:MAX_SHOWN]:
        details = []
        if task.day and task.day < today:
            details.append("atrasada")
        if task.due and (show_day or task.day != today or not task.all_day):
            moment = When(task.due.date(), None if task.all_day else task.due.time())
            details.append(describe(moment) if show_day or task.day != today else f"{task.due:%H:%M}")
        if store.importance(task) == 3:
            details.append("prioridade alta")
        lines.append(f"• {task.title}" + (f" · {', '.join(details)}" if details else ""))
    if len(tasks) > MAX_SHOWN:
        lines.append(f"… e mais {len(tasks) - MAX_SHOWN}.")
    return "\n".join(lines)


def glance() -> Dict[str, Any]:
    """Resumo de hoje para a tela inicial da janela: rotina, próximo bloco e tarefas. Vazio se desligada ou ilegível."""
    if not enabled() or not store.installed():
        return {}
    try:
        today, now = date.today(), datetime.now().time()
        blocks = store.routine(today)
        tasks = store.open_tasks()
    except KTasksError:
        return {}
    upcoming = next((b for b in blocks if b.status == 0 and b.end > now), None)
    return {
        "routine_done": sum(b.status == store.ROUTINE_DONE for b in blocks),
        "routine_total": len(blocks),
        "next": f"{upcoming.start:%H:%M} {upcoming.title}" if upcoming else "",
        "now": bool(upcoming and upcoming.start <= now),
        "tasks_today": sum(t.day == today for t in tasks),
        "overdue": sum(bool(t.day and t.day < today) for t in tasks),
    }
