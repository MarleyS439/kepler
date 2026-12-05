"""
Pedidos de rotina, do resumo do dia e do KTasks, atendidos sem o modelo de IA.

Com a integração ligada, os pedidos de tarefas reconhecidos para o Nextcloud vão para o KTasks, que já sincroniza
com ele. Quem disser "no Nextcloud" continua indo para o Nextcloud.
"""

import re
from typing import Any, Callable, Optional

from actions.intent_router import fold
from skills.ktasks.skill import enabled
from skills.nextcloud import requests as agenda
from skills.nextcloud.requests import _ASK, _PERIOD, _cut, _period

Run = Callable[..., str]

# Ações do Nextcloud que o KTasks atende no lugar dele, e qual ação dele faz o mesmo
_TAKEN = {"add_task": "add_task", "list_tasks": "list_tasks", "list_events": "day", "complete_task": "complete_task"}
_NAMED = re.compile(r"\s*\b(?:n[oa]|do|da|pelo|pro|para o|com o) (?:meu |app |aplicativo )?k ?tasks?\b")
_CLOUD = re.compile(r"\bnext ?cloud\b")
_ROUTINE = re.compile(rf"{_ASK}(?:como (?:esta|ta|anda|vai) )?(?:a |minha )?rotina{_PERIOD}")
_DAY = re.compile(
    r"(?:(?:como (?:e|sera|vai ser|esta|ta|fica) |me (?:fala|diz|conta|mostra) (?:d?o |como e )?|qual e |mostr(?:a|e) |ver |resum[oe] (?:d?o )?)?"
    rf"(?:o |do )?meu dia|resum[oe] do dia|(?:o |meu )?planejamento(?: do dia)?|plano do dia){_PERIOD}"
)
_OVERVIEW = re.compile(r"(?:o que (?:eu )?(?:tenho|tem|ha)|o que esta|mostr(?:a|e)|ver|resumo)?")


def route(run: Run) -> Run:
    """Desvia para o KTasks os pedidos de tarefas e agenda, quando a integração está ligada."""
    from skills.nextcloud.client import load_account

    def routed(skill: str, **args: Any) -> str:
        action = args.get("action")
        if skill == "nextcloud" and enabled():
            # Compromisso novo vai para o calendário do Nextcloud, se ele estiver conectado no Kepler
            if action in _TAKEN:
                return run("ktasks", **{**args, "action": _TAKEN[action]})
            if action == "add_event" and not load_account():
                return run("ktasks", **{**args, "action": "add_task"})
        return run(skill, **args)

    return routed


def router_for(text: str, run: Run) -> Run:
    """Quem atende os pedidos de tarefa desta frase: o Nextcloud, se ela o cita, ou o KTasks, se ligado."""
    return run if _CLOUD.search(fold(text)) else route(run)


def handle(text: str, run: Run) -> Optional[str]:
    """Atende pedidos de rotina, do dia e os que citam o KTasks. None se não for nenhum deles, ou se estiver desligado."""
    if not enabled():
        return None
    text, named = _cut(_NAMED, " ".join(text.split()).rstrip(" .!?"))
    folded = fold(text)
    if not folded and not named:
        return None
    match = _ROUTINE.fullmatch(folded)
    if match:
        return run("ktasks", action="list_routine", **_period(match, text))
    match = _DAY.fullmatch(folded)
    if match:
        return run("ktasks", action="day", **_period(match, text))
    if named:
        answer = agenda.handle(text, route(run))
        if answer:
            return answer
        if _OVERVIEW.fullmatch(folded):
            return run("ktasks", action="day")
    return None
