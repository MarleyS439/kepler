"""
Leitura dos dados do KTasks (tarefas, listas e rotina), direto do banco SQLite dele.

Só leitura: o banco é aberto em modo somente leitura, e o que muda passa pelo próprio KTasks (ktasks --add), que
cuida da sincronização com o Nextcloud. O diário fica de fora: nenhuma consulta daqui toca nas tabelas dele.
"""

import json
import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

# Estados do KTasks (src/core/task.h)
_COMPLETED, _CANCELLED = 2, 3
_DELETED = 3
ROUTINE_DONE, ROUTINE_SKIPPED = 1, 2


class KTasksError(RuntimeError):
    """O banco do KTasks não existe ou não pôde ser lido. A mensagem vai para o usuário."""


def database_path() -> Path:
    """Onde o KTasks guarda os dados: KTASKS_DB, ou a pasta de dados do usuário."""
    custom = os.getenv("KTASKS_DB")
    if custom:
        return Path(custom).expanduser()
    data = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return data / "ktasks" / "ktasks.db"


def installed() -> bool:
    return database_path().is_file()


@dataclass
class Task:
    """Tarefa pendente."""

    id: int
    title: str
    list_name: str
    due: Optional[datetime]
    all_day: bool
    priority: int
    repeats: bool
    tags: List[str] = field(default_factory=list)
    subtask: bool = False

    @property
    def day(self) -> Optional[date]:
        return self.due.date() if self.due else None


@dataclass
class Block:
    """Bloco da rotina num dia, com o que foi marcado nele."""

    id: int
    title: str
    start: time
    minutes: int
    category: str
    status: int = 0

    @property
    def end(self) -> time:
        total = min(self.start.hour * 60 + self.start.minute + self.minutes, 24 * 60 - 1)
        return time(total // 60, total % 60)


def _connect() -> sqlite3.Connection:
    """
    Abre o banco só para leitura. Com o KTasks fechado, os arquivos do modo WAL podem não existir, e aí o banco
    é lido como imutável, já que ninguém está escrevendo nele.
    """
    path = database_path()
    if not path.is_file():
        raise KTasksError("Não achei os dados do KTasks. Ele está instalado e já foi aberto alguma vez?")
    uri = path.resolve().as_uri()
    for flags in ("mode=ro", "mode=ro&immutable=1"):
        try:
            connection = sqlite3.connect(f"{uri}?{flags}", uri=True, timeout=3)
            connection.execute("SELECT 1 FROM tasks LIMIT 1")
            return connection
        except sqlite3.Error as exc:
            error = exc
    raise KTasksError(f"Não consegui ler os dados do KTasks ({error}).")


def _query(sql: str, params: Tuple = ()) -> List[tuple]:
    connection = _connect()
    try:
        return connection.execute(sql, params).fetchall()
    except sqlite3.Error as exc:
        raise KTasksError(f"Não consegui ler os dados do KTasks ({exc}).") from None
    finally:
        connection.close()


def _moment(value: str, all_day: bool) -> Optional[datetime]:
    """
    Data gravada pelo KTasks: as de dia inteiro ficam como "AAAA-MM-DDT00:00:00"; as com hora, em UTC.
    """
    if not value:
        return None
    try:
        if all_day:
            return datetime.combine(date.fromisoformat(value[:10]), time())
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().replace(tzinfo=None)


def open_tasks(list_name: str = "") -> List[Task]:
    """Tarefas pendentes, das com data mais próxima às sem data."""
    rows = _query(
        "SELECT t.id, t.title, COALESCE(l.name, ''), t.due_at, t.start_at, t.all_day, t.priority, t.rrule, t.tags, t.parent_uid "
        "FROM tasks t LEFT JOIN lists l ON l.id = t.list_id "
        "WHERE t.completed_at = '' AND t.status NOT IN (?, ?) AND t.sync_state <> ?",
        (_COMPLETED, _CANCELLED, _DELETED),
    )
    tasks = []
    for task_id, title, list_label, due, start, all_day, priority, rrule, tags, parent in rows:
        if list_name and list_label.casefold() != list_name.casefold():
            continue
        try:
            labels = [str(tag) for tag in json.loads(tags or "[]")]
        except ValueError:
            labels = []
        tasks.append(Task(task_id, title.strip() or "(sem título)", list_label, _moment(due or start, bool(all_day)), bool(all_day),
                          int(priority or 0), bool(rrule), labels, bool(parent)))
    return sorted(tasks, key=lambda t: (t.due is None, t.due or datetime.max, -importance(t), t.title.casefold()))


def importance(task: Task) -> int:
    """Prioridade em 0 a 3. O KTasks usa a escala do iCalendar: 1 é a mais alta, 9 a mais baixa, 0 é nenhuma."""
    if not task.priority:
        return 0
    return 3 if task.priority <= 4 else 2 if task.priority == 5 else 1


def lists() -> List[str]:
    return [name for (name,) in _query("SELECT name FROM lists ORDER BY sort_order, id")]


def newest_task_id() -> int:
    return _query("SELECT COALESCE(MAX(id), 0) FROM tasks")[0][0]


def task_after(task_id: int) -> Optional[Task]:
    """A primeira tarefa criada depois de 'task_id', para confirmar o que o KTasks entendeu."""
    found = [t for t in _all_after(task_id)]
    return found[0] if found else None


def _all_after(task_id: int) -> Iterator[Task]:
    rows = _query(
        "SELECT t.id, t.title, COALESCE(l.name, ''), t.due_at, t.start_at, t.all_day, t.priority, t.rrule, t.tags "
        "FROM tasks t LEFT JOIN lists l ON l.id = t.list_id WHERE t.id > ? ORDER BY t.id",
        (task_id,),
    )
    for found_id, title, list_label, due, start, all_day, priority, rrule, tags in rows:
        yield Task(found_id, title, list_label, _moment(due or start, bool(all_day)), bool(all_day), int(priority or 0), bool(rrule))


# ---- rotina

def _occurs(row: tuple, day: date) -> bool:
    """
    O bloco acontece nesse dia? Mesma regra do KTasks (RoutineManager::matchesDate).
    row: (days_mask, specific_date, start_date, repeat_freq, repeat_interval, created_at)
    """
    days_mask, specific, start, freq, interval, created = row
    if specific:
        return specific[:10] == day.isoformat()
    start_day = _date(start)
    if start_day and day < start_day:
        return False
    interval = max(1, int(interval or 1))
    anchor = start_day or (_moment(created, False).date() if _moment(created or "", False) else date(2000, 1, 3))
    freq = (freq or "WEEKLY").upper()
    if freq == "DAILY":
        return (day - anchor).days % interval == 0
    if freq in ("MONTHLY", "YEARLY"):
        last = (date(day.year + day.month // 12, day.month % 12 + 1, 1) - timedelta(days=1)).day
        if day.day != min(anchor.day, last):
            return False
        if freq == "YEARLY":
            return day.month == anchor.month and (day.year - anchor.year) % interval == 0
        return ((day.year - anchor.year) * 12 + day.month - anchor.month) % interval == 0
    if not int(days_mask or 0) & (1 << day.weekday()):
        return False
    if interval == 1:
        return True
    weeks = ((day - timedelta(days=day.weekday())) - (anchor - timedelta(days=anchor.weekday()))).days // 7
    return weeks % interval == 0


def _date(value: str) -> Optional[date]:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def routine(day: date) -> List[Block]:
    """Blocos da rotina num dia, em ordem de horário, com o que foi marcado (feito ou pulado)."""
    rows = _query(
        "SELECT id, title, start_minute, duration_minutes, category, days_mask, specific_date, start_date, repeat_freq, "
        "repeat_interval, created_at FROM routine_blocks WHERE active = 1 AND deleted = 0"
    )
    marks = dict(_query("SELECT block_id, status FROM routine_logs WHERE log_date = ?", (day.isoformat(),)))
    blocks = []
    for block_id, title, start, minutes, category, *rule in rows:
        if not _occurs(tuple(rule), day):
            continue
        start = max(0, min(int(start or 0), 24 * 60 - 1))
        blocks.append(Block(block_id, title.strip() or "(sem título)", time(start // 60, start % 60), int(minutes or 0),
                            category or "", int(marks.get(block_id, 0))))
    return sorted(blocks, key=lambda b: (b.start, b.id))


# ---- agenda externa (KOrganizer), como o KTasks lê

def calendar_files() -> List[Path]:
    """Arquivos .ics que o KTasks mostra na agenda: os do KOrganizer e os extras escolhidos nele."""
    config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    data = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    found: List[Path] = []
    settings = _ini(config / "ktasksrc")
    if settings.get("integrateKOrganizer", "true").lower() != "false":
        for resource in sorted(config.glob("akonadi_ical_resource_*rc")):
            path = _ini(resource).get("Path", "")
            if path:
                found.append(Path(path.replace("$HOME", str(Path.home()))).expanduser())
        found.append(data / "apps" / "korganizer" / "std.ics")
    found += [Path(p.strip()).expanduser() for p in settings.get("extraIcsPaths", "").split(",") if p.strip()]
    unique: List[Path] = []
    for path in found:
        if path.is_file() and path.resolve() not in unique:
            unique.append(path.resolve())
    return unique


def _ini(path: Path) -> dict:
    """Chaves de um arquivo de configuração do KDE, sem as seções. "Path[$e]" vira "Path"."""
    values = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, value = line.partition("=")
            if sep and not line.startswith(("#", "[")):
                values[re.sub(r"\[.*\]$", "", key.strip())] = value.strip()
    except OSError:
        pass
    return values


@dataclass
class Event:
    title: str
    start: datetime
    end: Optional[datetime]
    all_day: bool


def events(first: date, last: date) -> List[Event]:
    """Compromissos dos arquivos .ics entre 'first' e o dia antes de 'last'. Os que se repetem só aparecem no dia de início."""
    from skills.nextcloud.client import parse_items

    found = []
    for path in calendar_files():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for item in parse_items(text, "VEVENT"):
            if item.start and first <= item.start.date() < last:
                found.append(Event(item.title or "(sem título)", item.start, item.end, item.all_day))
    return sorted(found, key=lambda e: (e.start, not e.all_day))
