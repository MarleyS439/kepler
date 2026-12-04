"""
Skill do Nextcloud: cria e consulta tarefas e eventos na conta do usuário.

As datas chegam como a pessoa disse ("sexta às 15h") e são interpretadas por core.when.
"""

import re
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from actions.intent_router import fold
from core.when import When, WhenError, describe, describe_day, extract, period_of, tidy
from skills.base import Skill
from skills.document.finder import similarity
from skills.nextcloud.client import Account, Client, Collection, Item, NextcloudError, load_account

NOT_CONNECTED = "Seu Nextcloud ainda não está conectado. Use /nextcloud para conectar."
MAX_SHOWN = 15


class NextcloudSkill(Skill):
    """Tarefas e agenda do Nextcloud."""

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        """Identificador da ferramenta."""
        return "nextcloud"

    @property
    def description(self) -> str:
        """Descrição da ferramenta para o modelo."""
        return "Cria, lista e conclui tarefas, e cria e lista eventos na agenda do Nextcloud do usuário."

    @property
    def parameters(self) -> Dict[str, Any]:
        """Parâmetros aceitos."""
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add_task", "add_event", "list_tasks", "list_events", "complete_task"], "description": "Ação."},
                "title": {"type": "string", "description": "Nome da tarefa ou do evento, sem a data."},
                "when": {"type": "string", "description": "Data e hora com as palavras do usuário, sem converter. Ex: 'sexta das 14h às 16h', 'amanhã'."},
                "list": {"type": "string", "description": "Nome da lista ou do calendário, só se o usuário citar."},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """Executa a ação e devolve a confirmação ou a lista, pronta para o usuário."""
        actions: Dict[str, Callable[..., str]] = {
            "add_task": self._add_task, "add_event": self._add_event, "list_tasks": self._list_tasks,
            "list_events": self._list_events, "complete_task": self._complete_task,
        }
        action = actions.get(str(kwargs.get("action") or ""))
        if not action:
            return "Erro: ação do Nextcloud não reconhecida."
        account = load_account()
        if not account:
            return NOT_CONNECTED
        title, moment, wanted = (" ".join(str(kwargs.get(key) or "").split()) for key in ("title", "when", "list"))
        try:
            return action(Client(account), account, title[:300], moment[:200], wanted)
        except (NextcloudError, WhenError) as exc:
            return f"Erro: {exc}"

    # ---- criar

    @staticmethod
    def _understand(title: str, moment: str) -> Tuple[str, Optional[When]]:
        """Nome e data, que podem ter vindo juntos no título."""
        rest, inside = extract(title) if title else ("", None)
        if not moment:
            return rest, inside
        _, when = extract(moment)
        if when is None:
            raise WhenError(f"Não entendi a data '{moment}'. Diga como 'sexta às 15h' ou 'dia 20'.")
        # O modelo às vezes repete a data no título; se for outra, ela faz parte do nome
        return (rest if inside and rest and inside.day == when.day else title), when

    def _add_task(self, client: Client, account: Account, title: str, moment: str, wanted: str) -> str:
        name, when = self._understand(title, moment)
        if not name:
            return "Qual é a tarefa?"
        name = _capitalize(name)
        target = choose(client.collections(), True, wanted, account.tasks)
        client.add_task(target, name, when.begins if when else None, bool(when and not when.start), remind=True)
        due = f", para {describe(when)}" if when else ""
        return f"Tarefa criada no Nextcloud: {name}{due} (lista {target.name}).{_past(when)}"

    def _add_event(self, client: Client, account: Account, title: str, moment: str, wanted: str) -> str:
        name, when = self._understand(title, moment)
        if not name:
            return "Qual é o nome do evento?"
        if not when:
            return f"Para quando é \"{name}\"? Diga o dia e, se tiver, a hora."
        name = _capitalize(name)
        target = choose(client.collections(), False, wanted, account.agenda)
        client.add_event(target, name, when.begins, when.end, when.start is None)
        length = "" if when.start is None or when.end else ", com 1 hora"
        return f"Evento criado no Nextcloud: {name}, {describe(when)}{length} (calendário {target.name}).{_past(when)}"

    # ---- consultar

    def _list_events(self, client: Client, _: Account, title: str, moment: str, wanted: str) -> str:
        first, last, label = period_of(moment or title)
        calendars = [c for c in client.collections() if c.events]
        if wanted:
            calendars = [choose(calendars, False, wanted, "", write=False)]
        found = sorted((i for c in calendars for i in client.events(c, first, last)), key=lambda i: (i.start, not i.all_day))
        # O mesmo evento pode estar em um calendário próprio e em um compartilhado
        events = list({(i.title, i.start): i for i in found}.values())
        if not events:
            return f"Você não tem nada na agenda {label}."
        lines, current = [], None
        single = last - first == timedelta(days=1)
        for item in events[:MAX_SHOWN]:
            day = max(item.start.date(), first)
            if day != current and not single:
                lines.append(f"{describe_day(day).capitalize()}:")
            current = day
            hour = "dia inteiro" if item.all_day else f"{item.start:%H:%M}" + (f" às {item.end:%H:%M}" if item.end and item.end != item.start else "")
            lines.append(f"• {hour}: {item.title or '(sem título)'}")
        if len(events) > MAX_SHOWN:
            lines.append(f"… e mais {len(events) - MAX_SHOWN}.")
        return f"Sua agenda {label}:\n" + "\n".join(lines)

    def _list_tasks(self, client: Client, _: Account, title: str, moment: str, wanted: str) -> str:
        lists = [c for c in client.collections() if c.tasks]
        if wanted:
            lists = [choose(lists, True, wanted, "", write=False)]
        tasks = self._sorted_tasks(client, lists)
        label = ""
        if moment or title:
            first, last, label = period_of(moment or title)
            # As atrasadas também são para agora
            tasks = [t for t in tasks if t.start and t.start.date() < last and (t.start.date() >= first or first <= datetime.now().date())]
            label = f" até {label}" if last - first == timedelta(days=1) and first > datetime.now().date() else f" {label}"
        if not tasks:
            return f"Você não tem tarefas pendentes{label}."
        today = datetime.now().date()
        lines = []
        for task in tasks[:MAX_SHOWN]:
            due = ""
            if task.start:
                due = f" · {'atrasada, ' if task.start.date() < today else ''}{describe(When(task.start.date(), None if task.all_day else task.start.time()))}"
            lines.append(f"• {task.title}{due}")
        if len(tasks) > MAX_SHOWN:
            lines.append(f"… e mais {len(tasks) - MAX_SHOWN}.")
        return f"Suas tarefas pendentes{label}:\n" + "\n".join(lines)

    @staticmethod
    def _sorted_tasks(client: Client, lists: List[Collection]) -> List[Item]:
        tasks = {t.uid or t.path: t for c in lists for t in client.open_tasks(c)}
        return sorted(tasks.values(), key=lambda t: (t.start is None, t.start or datetime.min, t.title.lower()))

    # ---- concluir

    def _complete_task(self, client: Client, _: Account, title: str, moment: str, wanted: str) -> str:
        if not title:
            return "Qual tarefa você concluiu?"
        tasks = self._sorted_tasks(client, [c for c in client.collections() if c.tasks and c.writable])
        ranked = sorted(((similarity(title, t.title), t) for t in tasks), key=lambda pair: pair[0], reverse=True)
        matches = [(score, t) for score, t in ranked if score >= 0.75 and score >= ranked[0][0] - 0.08]
        exact = [(s, t) for s, t in matches if fold(tidy(t.title)) == fold(tidy(title))]
        matches = exact if len(exact) == 1 else matches
        if not matches:
            return f"Não achei uma tarefa pendente parecida com \"{title}\"."
        if len(matches) > 1:
            return "Há mais de uma tarefa parecida. Diga o nome completo:\n" + "\n".join(f"• {t.title}" for _, t in matches[:6])
        task = matches[0][1]
        if task.repeats:
            return f"\"{task.title}\" se repete, e concluir por aqui encerraria todas. Marque no próprio Nextcloud."
        client.complete(task)
        return f"Tarefa concluída: {task.title}."


def choose(collections: List[Collection], tasks: bool, wanted: str, default: str, write: bool = True) -> Collection:
    """
    Lista ou calendário a usar: o que a pessoa citou, o padrão escolhido por ela ou o mais provável.

    Raises:
        NextcloudError: Não há lista com esse nome, ou nenhuma que aceite o item.
    """
    usable = [c for c in collections if (c.tasks if tasks else c.events) and (c.writable or not write)]
    kind = "lista de tarefas" if tasks else "calendário"
    if not usable:
        raise NextcloudError(f"Sua conta não tem um {kind} em que eu possa escrever." if not tasks else "Sua conta não tem uma lista de tarefas em que eu possa escrever.")
    if wanted:
        score, found = max(((similarity(wanted, c.name), c) for c in usable), key=lambda pair: pair[0])
        if score < 0.75:
            raise NextcloudError(f"Não achei {'a' if tasks else 'o'} {kind} '{wanted}'. Existem: {', '.join(c.name for c in usable)}.")
        return found
    chosen = next((c for c in usable if default and c.path == default), None)
    if chosen:
        return chosen

    def rank(c: Collection) -> Tuple[bool, bool, bool]:
        named = bool(re.search(r"taref|task|to-?do|afazer|pendenc", fold(c.name)))
        # Os calendários compartilhados por outras pessoas ficam por último
        return "_shared_by_" in c.path, named is not tasks, not c.path.rstrip("/").endswith("/personal")

    return min(usable, key=rank)


def _capitalize(text: str) -> str:
    return text[:1].upper() + text[1:]


def _past(when: Optional[When]) -> str:
    if when and when.start and when.begins < datetime.now():
        return " Atenção: esse horário já passou."
    return ""
