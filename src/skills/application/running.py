"""
Programas abertos: liga os itens do menu do sistema aos processos em execução.

O nome do menu ("Visual Studio Code") quase nunca é o nome do processo ("code"), e a fala erra nomes
("fire fox"). Procurar só entre o que está aberto permite aceitar nomes aproximados sem confundir programas.
"""

import difflib
import os
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Set

import psutil

from actions.intent_router import normalize_input
from skills.application.desktop_entries import DesktopApp, installed_apps

# Programas que executam outros: o nome que interessa vem depois deles
_LAUNCHERS = frozenset({"env", "open-terminal.sh"})
_INTERPRETERS = ("python", "electron", "node", "bash", "sh", "java", "perl", "gjs")
_MIN_SIMILARITY = 0.75


class RunningApp(NamedTuple):
    """Programa aberto e os processos principais dele, sem os filhos."""

    name: str
    process_name: str
    processes: List[psutil.Process]


def process_name(app: DesktopApp) -> str:
    """Nome do executável de um item do menu, sem os programas que só o iniciam."""
    for part in app.command:
        name = Path(part).name
        if name not in _LAUNCHERS and "=" not in part:
            return name
    return ""


def _own_processes() -> Dict[str, List[psutil.Process]]:
    """Processos do usuário por nome, exceto os que já terminaram e aqueles de que o assistente depende."""
    me = psutil.Process()
    spared = {me.pid, *(p.pid for p in me.parents())}
    found: Dict[str, List[psutil.Process]] = {}
    for process in psutil.process_iter(["name", "exe", "cmdline", "uids", "status"]):
        info = process.info
        if not info["uids"] or info["uids"].real != os.getuid() or info["status"] == psutil.STATUS_ZOMBIE or process.pid in spared:
            continue
        command = info["cmdline"] or [""]
        names: Set[str] = {info["name"] or "", Path(info["exe"] or "").name, Path(command[0]).name}
        if len(command) > 1 and Path(info["exe"] or command[0]).name.startswith(_INTERPRETERS):
            names.add(Path(command[1]).name)
        for name in names - {""}:
            found.setdefault(name, []).append(process)
    return found


def _main_processes(processes: List[psutil.Process]) -> List[psutil.Process]:
    """Deixa de fora os processos cujo pai também está na lista: eles terminam junto com ele."""
    pids = {p.pid for p in processes}
    main = []
    for process in processes:
        try:
            if process.ppid() not in pids:
                main.append(process)
        except psutil.Error:
            pass
    return main


def _processes_of(app: DesktopApp, processes: Dict[str, List[psutil.Process]]) -> List[psutil.Process]:
    """
    Processos de um item do menu. Páginas instaladas como aplicativo e jogos usam o executável de outro programa:
    nesse caso só valem os processos com os mesmos argumentos, para não fechar o navegador inteiro no lugar delas.
    """
    name = process_name(app)
    found = processes.get(name, [])
    if any(process_name(other) == name and len(other.command) < len(app.command) for other in installed_apps().values()):
        return [p for p in found if set(app.command[1:]) <= set(p.info["cmdline"] or [])]
    return found


def find_running(query: str) -> Optional[RunningApp]:
    """Localiza um programa aberto pelo nome do menu ou do processo: exato e, se não houver, aproximado."""
    wanted = normalize_input(query).strip(" .!?")
    if not wanted:
        return None
    processes = _own_processes()
    apps = installed_apps()
    if wanted in apps:
        # Nome exato: se este não está aberto, um parecido não serve
        opened = {wanted: apps[wanted]} if _processes_of(apps[wanted], processes) else {}
    else:
        opened = {alias: app for alias, app in apps.items() if process_name(app) in processes and _processes_of(app, processes)}
    app = opened.get(wanted)
    if not app and wanted in processes and wanted not in apps:
        return RunningApp(query.strip(), wanted, _main_processes(processes[wanted]))
    if not app:
        # "fire fox" e "firefox" só diferem no espaço
        joined = {alias.replace(" ", ""): alias for alias in opened}
        close = difflib.get_close_matches(wanted.replace(" ", ""), joined, n=1, cutoff=_MIN_SIMILARITY)
        if not close:
            return None
        app = opened[joined[close[0]]]
    return RunningApp(app.name, process_name(app), _main_processes(_processes_of(app, processes)))


def close(app: RunningApp, timeout: float = 5) -> bool:
    """Pede que o programa encerre e confere se ele encerrou mesmo. Não força: pode haver algo por salvar."""
    for process in app.processes:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(app.processes, timeout=timeout)
    return not any(_is_alive(process) for process in alive)


def _is_alive(process: psutil.Process) -> bool:
    try:
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False
