"""Integração com o KTasks: leitura do banco, rotina, criação pelo app, roteamento e a chave liga/desliga."""

import contextlib
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import config  # noqa: E402
from skills.ktasks import skill as ktasks  # noqa: E402
from skills.ktasks import store  # noqa: E402

SCHEMA = """
CREATE TABLE lists (id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '', sort_order REAL NOT NULL DEFAULT 0);
CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT NOT NULL DEFAULT '', list_id INTEGER NOT NULL DEFAULT 1,
    parent_uid TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', priority INTEGER NOT NULL DEFAULT 0,
    start_at TEXT NOT NULL DEFAULT '', due_at TEXT NOT NULL DEFAULT '', all_day INTEGER NOT NULL DEFAULT 1,
    completed_at TEXT NOT NULL DEFAULT '', status INTEGER NOT NULL DEFAULT 0, tags TEXT NOT NULL DEFAULT '[]',
    rrule TEXT NOT NULL DEFAULT '', sync_state INTEGER NOT NULL DEFAULT 1);
CREATE TABLE routine_blocks (id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT '', start_minute INTEGER NOT NULL DEFAULT 540,
    duration_minutes INTEGER NOT NULL DEFAULT 60, days_mask INTEGER NOT NULL DEFAULT 127, specific_date TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT '',
    deleted INTEGER NOT NULL DEFAULT 0, start_date TEXT NOT NULL DEFAULT '', repeat_freq TEXT NOT NULL DEFAULT 'WEEKLY',
    repeat_interval INTEGER NOT NULL DEFAULT 1);
CREATE TABLE routine_logs (block_id INTEGER NOT NULL, log_date TEXT NOT NULL, status INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (block_id, log_date));
CREATE TABLE journal_entries (id INTEGER PRIMARY KEY, title TEXT, content TEXT);
"""


class Database:
    """Um banco do KTasks de mentira, numa pasta temporária, apontado por KTASKS_DB."""

    def __init__(self, test: unittest.TestCase):
        folder = tempfile.TemporaryDirectory()
        test.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "ktasks.db"
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO lists (id, name) VALUES (1, 'Tarefas'), (2, 'Faculdade')")
            db.execute("INSERT INTO journal_entries (title, content) VALUES ('Segredo', 'texto do diário')")
        env = patch.dict(os.environ, {"KTASKS_DB": str(self.path)})
        env.start()
        test.addCleanup(env.stop)

    @contextlib.contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def task(self, title, due="", all_day=1, **extra):
        columns = {"title": title, "due_at": due, "all_day": all_day, **extra}
        with self.connect() as db:
            db.execute(f"INSERT INTO tasks ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", tuple(columns.values()))

    def block(self, title, start, minutes=60, **extra):
        columns = {"title": title, "start_minute": start, "duration_minutes": minutes, **extra}
        with self.connect() as db:
            db.execute(f"INSERT INTO routine_blocks ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", tuple(columns.values()))
            return db.execute("SELECT MAX(id) FROM routine_blocks").fetchone()[0]


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(self)

    def test_only_open_tasks_with_local_times(self):
        today = date.today()
        # A reunião precisa cair depois do boleto (hoje 00:00) para a ordenação ser determinística
        # independentemente da data em que o teste roda; data relativa a hoje evita o bug de calendário.
        later = today + timedelta(days=2)
        self.db.task("Pagar boleto", f"{today.isoformat()}T00:00:00")
        self.db.task("Reunião", f"{later.isoformat()}T13:00:00Z", all_day=0, list_id=2)
        self.db.task("Feita", completed_at="2026-12-01T10:00:00Z", status=2)
        self.db.task("Cancelada", status=3)
        self.db.task("Apagada, esperando sincronizar", sync_state=3)
        tasks = store.open_tasks()
        self.assertEqual([t.title for t in tasks], ["Pagar boleto", "Reunião"])
        meeting = tasks[1]
        expected = datetime(later.year, later.month, later.day, 13, tzinfo=__import__("datetime").timezone.utc).astimezone().replace(tzinfo=None)
        self.assertEqual(meeting.due, expected, "as datas com hora ficam em UTC no banco")
        self.assertEqual(meeting.list_name, "Faculdade")
        self.assertEqual([t.title for t in store.open_tasks("faculdade")], ["Reunião"])

    def test_routine_follows_ktasks_rules(self):
        monday = date(2026, 12, 7)
        self.db.block("Dias úteis", 360, days_mask=0b0011111, start_date="2026-11-22")
        self.db.block("Fim de semana", 600, days_mask=0b1100000)
        self.db.block("Quinzenal", 420, days_mask=0b0000001, repeat_interval=2, start_date="2026-12-07")
        self.db.block("Diário a cada 3 dias", 480, repeat_freq="DAILY", repeat_interval=3, start_date="2026-12-06")
        self.db.block("Só num dia", 900, days_mask=0, specific_date="2026-12-08")
        self.db.block("Desativado", 300, active=0)
        self.db.block("Apagado", 300, deleted=1)
        self.db.block("Começa depois", 300, start_date="2027-01-01")
        self.assertEqual([b.title for b in store.routine(monday)], ["Dias úteis", "Quinzenal"])
        self.assertEqual([b.title for b in store.routine(monday + timedelta(days=1))], ["Dias úteis", "Só num dia"])
        self.assertEqual([b.title for b in store.routine(monday + timedelta(days=7))], ["Dias úteis"], "a cada duas semanas")
        self.assertEqual([b.title for b in store.routine(date(2026, 12, 9))], ["Dias úteis", "Diário a cada 3 dias"])
        self.assertEqual([b.title for b in store.routine(date(2026, 12, 12))], ["Diário a cada 3 dias", "Fim de semana"])

    def test_routine_shows_what_was_marked(self):
        block = self.db.block("Treino", 360, 50)
        today = date.today()
        with self.db.connect() as db:
            db.execute("INSERT INTO routine_logs VALUES (?, ?, 1)", (block, today.isoformat()))
        found = store.routine(today)[0]
        self.assertEqual((found.status, found.start, found.end), (store.ROUTINE_DONE, time(6, 0), time(6, 50)))

    def test_never_reads_the_journal(self):
        source = Path(store.__file__).read_text() + Path(ktasks.__file__).read_text()
        self.assertNotRegex(source, re.compile(r"journal_\w+", re.IGNORECASE))
        queries = []
        original = store._connect

        def spy():
            connection = original()
            connection.set_trace_callback(queries.append)
            return connection

        with patch.object(store, "_connect", spy):
            store.open_tasks(), store.routine(date.today()), store.lists()
        self.assertTrue(queries)
        self.assertFalse([q for q in queries if "journal" in q.lower()])

    def test_database_is_read_only(self):
        connection = store._connect()
        with self.assertRaises(sqlite3.OperationalError):
            connection.execute("DELETE FROM tasks")
        connection.close()

    def test_missing_database(self):
        with patch.dict(os.environ, {"KTASKS_DB": "/nao/existe/ktasks.db"}):
            self.assertFalse(store.installed())
            with self.assertRaises(store.KTasksError):
                store.open_tasks()


class SkillTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(self)
        switch = patch.object(config, "KTASKS", True)
        switch.start()
        self.addCleanup(switch.stop)
        self.skill = ktasks.KTasksSkill()

    def test_day_joins_routine_tasks_and_overdue(self):
        today = date.today()
        self.db.block("Estágio", 540, 405)
        self.db.task("Entregar relatório", f"{today.isoformat()}T00:00:00")
        self.db.task("Pagar luz", f"{(today - timedelta(days=2)).isoformat()}T00:00:00", priority=1)
        self.db.task("Algum dia")
        answer = self.skill.execute(action="day")
        self.assertIn("no KTasks: 1 bloco de rotina e 2 tarefas (1 atrasada).", answer)
        # Depende da hora do teste: o bloco ainda vem, está acontecendo ou já passou
        self.assertRegex(answer, r"\n(Próximo: Estágio, às 09:00 \(daqui a .+\)|Agora: Estágio, até 15:45|Não há mais nada com horário hoje)\.\n")
        self.assertIn("Rotina · 0 de 1 feitos", answer)
        self.assertIn("09:00–15:45 Estágio", answer)
        self.assertIn("• Entregar relatório", answer)
        self.assertIn("Pagar luz · atrasada", answer)
        self.assertIn("prioridade alta", answer)
        self.assertNotIn("Algum dia", answer, "o resumo do dia só traz o que tem data")

    def test_window_gets_the_day_as_a_card(self):
        today = date.today()
        self.db.block("Estágio", 540, 405)
        self.db.task("Pagar luz", f"{(today - timedelta(days=2)).isoformat()}T00:00:00")
        sent = []
        with patch("ui.events.active", return_value=True), \
                patch("ui.events.emit", side_effect=lambda kind, **data: sent.append((kind, data)) or True):
            answer = self.skill.execute(action="day")
        kind, card = sent[-1]
        self.assertEqual(kind, "agenda")
        self.assertEqual(card["text"], answer, "a janela troca exatamente este texto pelo cartão")
        self.assertEqual((card["done"], card["total"]), (0, 1))
        states = {item["title"]: item["state"] for item in card["items"]}
        self.assertIn(states["Estágio"], ("upcoming", "now", "passed"))
        self.assertEqual(states["Pagar luz"], "late")
        self.assertTrue(all({"title", "detail", "section", "time"} <= set(item) for item in card["items"]))

    def test_disabled_integration_does_nothing(self):
        with patch.object(config, "KTASKS", False):
            self.assertFalse(self.skill.available())
            self.assertEqual(self.skill.execute(action="day"), ktasks.DISABLED)

    def test_add_task_goes_through_the_app_with_the_date_resolved(self):
        tomorrow = date.today() + timedelta(days=1)

        def ktasks_app(args, **_):
            # O KTasks de verdade interpreta o texto e grava a tarefa; aqui, só gravamos o que ele entenderia
            self.assertEqual(args[1], "--add")
            self.assertEqual(args[2], f"Pagar boleto {tomorrow.isoformat()} 09:00")
            local = datetime.combine(tomorrow, time(9)).astimezone()
            self.db.task("Pagar boleto", local.astimezone(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), all_day=0)

        with patch.object(ktasks.shutil, "which", return_value="/usr/bin/ktasks"), patch.object(ktasks.subprocess, "Popen", side_effect=ktasks_app):
            answer = self.skill.execute(action="add_task", title="pagar boleto", when="amanhã às 9h")
        self.assertTrue(answer.startswith("Tarefa criada no KTasks: Pagar boleto, para amanhã"), answer)
        self.assertIn("09:00", answer)

    def test_recurring_tasks_are_left_to_ktasks(self):
        sent = []
        with patch.object(ktasks.shutil, "which", return_value="/usr/bin/ktasks"), \
             patch.object(ktasks.subprocess, "Popen", side_effect=lambda args, **_: sent.append(args[2])), \
             patch.object(ktasks, "CONFIRM_SECONDS", 0.3):
            answer = self.skill.execute(action="add_task", title="academia", when="toda segunda às 7h")
        self.assertEqual(sent, ["Academia toda segunda às 7h"])
        self.assertIn("ainda não confirmou", answer)

    def test_list_needs_one_word_and_must_exist(self):
        with patch.object(ktasks.shutil, "which", return_value="/usr/bin/ktasks"), patch.object(ktasks.subprocess, "Popen") as popen:
            answer = self.skill.execute(action="add_task", title="comprar tinta", list="Casa")
        self.assertIn("Não achei a lista 'Casa'", answer)
        popen.assert_not_called()

    def test_completing_is_explained_not_faked(self):
        self.db.task("Pagar boleto")
        answer = self.skill.execute(action="complete_task", title="pagar o boleto")
        self.assertIn("Ainda não consigo concluir", answer)
        self.assertIn("\"Pagar boleto\"", answer)
        with self.db.connect() as db:
            self.assertEqual(db.execute("SELECT completed_at FROM tasks").fetchone()[0], "")

    def test_glance_for_the_window(self):
        today = date.today()
        self.db.block("Cedo", 0, 1)
        self.db.block("Tarde da noite", 23 * 60 + 58, 1)
        self.db.task("Hoje", f"{today.isoformat()}T00:00:00")
        self.db.task("Atrasada", f"{(today - timedelta(days=1)).isoformat()}T00:00:00")
        summary = ktasks.glance()
        self.assertEqual((summary["routine_total"], summary["tasks_today"], summary["overdue"]), (2, 1, 1))
        self.assertEqual(summary["next"], "23:58 Tarde da noite")
        with patch.object(config, "KTASKS", False):
            self.assertEqual(ktasks.glance(), {})


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.db = Database(self)
        self.calls = []

    def run_skill(self, skill, **args):
        self.calls.append((skill, args.get("action")))
        return "ok"

    def handle(self, text, enabled=True):
        from actions import deterministic_router as router

        self.calls.clear()
        with patch.object(config, "KTASKS", enabled), patch.object(router, "_run", self.run_skill), \
             patch("skills.nextcloud.client.load_account", return_value=None):
            router.handle_deterministic_command(text)
        return self.calls

    def test_task_requests_go_to_ktasks_when_enabled(self):
        self.assertEqual(self.handle("minhas tarefas"), [("ktasks", "list_tasks")])
        self.assertEqual(self.handle("crie a tarefa pagar boleto amanhã"), [("ktasks", "add_task")])
        self.assertEqual(self.handle("como está meu dia?"), [("ktasks", "day")])
        self.assertEqual(self.handle("minha rotina de amanhã"), [("ktasks", "list_routine")])
        self.assertEqual(self.handle("tarefas desta semana"), [("ktasks", "list_tasks")])
        self.assertEqual(self.handle("me lembre de ligar para o dentista"), [("ktasks", "add_task")])

    def test_nextcloud_when_named_or_disabled(self):
        self.assertEqual(self.handle("quais tarefas tenho no nextcloud"), [("nextcloud", "list_tasks")])
        self.assertEqual(self.handle("minhas tarefas", enabled=False), [("nextcloud", "list_tasks")])
        self.assertEqual(self.handle("como está meu dia?", enabled=False), [])

    def test_unrelated_phrases_stay_out(self):
        self.assertEqual(self.handle("como está o dia hoje?"), [])
        self.assertEqual(self.handle("bom dia"), [])


class SwitchTest(unittest.TestCase):
    def test_command_and_phrases(self):
        from ui import commands

        Database(self)
        saved = {}
        with patch.object(config.settings, "save", lambda **values: saved.update(values)), \
             patch.object(config, "KTASKS", False), patch.object(commands, "notice"):
            self.assertTrue(commands.handle_command("ativar integração com o KTasks"))
            self.assertTrue(config.KTASKS)
            self.assertTrue(commands.handle_command("/ktasks off"))
            self.assertFalse(config.KTASKS)
            with patch.dict(os.environ, {"KTASKS_DB": "/nao/existe.db"}):
                commands.handle_command("/ktasks on")
            self.assertFalse(config.KTASKS, "sem o KTasks instalado, não liga")
        self.assertEqual(saved, {"ktasks": False})

    def test_disabled_skill_is_hidden_from_the_model(self):
        from skills.registry import registry

        with patch.object(config, "KTASKS", False):
            self.assertNotIn("ktasks", [t["function"]["name"] for t in registry.to_ollama_tools()])
            self.assertIn("desligada", registry.execute("ktasks", action="day"))
        with patch.object(config, "KTASKS", True):
            self.assertIn("ktasks", [t["function"]["name"] for t in registry.to_ollama_tools()])


if __name__ == "__main__":
    unittest.main()
