"""
Janela do KDE: fila de mensagens, rodapé das respostas e carregamento do QML.

A janela usa o Python e o Qt do sistema. Sem o PySide6 estes testes são pulados; no CI ele vem do pip. O QML
só é carregado quando o Kirigami do KDE está instalado.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
DESKTOP_DIR = Path(__file__).resolve().parent.parent / "src" / "desktop"

try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "sem PySide6")
class WindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings_dir = tempfile.TemporaryDirectory()
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, cls.settings_dir.name)
        cls.app = QApplication.instance() or QApplication([])
        sys.path.insert(0, str(DESKTOP_DIR))
        import app

        cls.module = app

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(str(DESKTOP_DIR))
        cls.settings_dir.cleanup()

    def setUp(self):
        self.backend = self.module.Backend()
        self.sent = []
        self.backend.engine.send = lambda kind, **data: self.sent.append(data.get("text"))

    def event(self, kind, **data):
        self.backend._on_event({"type": kind, **data})
        self.app.processEvents()

    def test_messages_typed_during_an_answer_wait_in_line(self):
        self.backend.send("primeira")
        self.event("busy", value=True)
        for text in ("segunda", "terceira", "quarta"):
            self.backend.send(text)
        self.assertEqual(self.sent, ["primeira"])
        queued = self.backend.queue
        self.assertEqual([item["text"] for item in queued], ["segunda", "terceira", "quarta"])
        self.backend.unqueue(queued[1]["id"])
        self.backend.editQueued(queued[0]["id"], "segunda editada")
        self.event("busy", value=False)
        self.assertEqual(self.sent, ["primeira", "segunda editada"])
        self.event("busy", value=True)
        self.event("busy", value=False)
        self.assertEqual(self.sent, ["primeira", "segunda editada", "quarta"])
        self.assertEqual(self.backend.queue, [])

    def test_editing_holds_the_queue(self):
        self.event("busy", value=True)
        self.backend.send("a")
        self.backend.pauseQueue(True)
        self.event("busy", value=False)
        self.assertEqual(self.sent, [])
        self.backend.pauseQueue(False)
        self.assertEqual(self.sent, ["a"])

    def test_new_conversation_clears_the_queue(self):
        self.event("busy", value=True)
        self.backend.send("a")
        self.backend.newConversation()
        self.assertEqual(self.backend.queue, [])

    def test_footer_marks_answers_that_stopped_early(self):
        changes = []
        self.backend.answerRefChanged.connect(lambda: changes.append(self.backend.answerRef))
        self.event("user", text="pergunta")
        self.event("reply", note="modelo")
        self.event("text", delta="Resposta.")
        self.event("footer", text="1s", ref="r1", more=True)
        conversation = self.backend.conversation
        footer = conversation.index(conversation.rowCount() - 1)
        self.assertEqual(conversation.data(footer, conversation.KIND), "footer")
        self.assertEqual(conversation.data(footer, conversation.STYLE), "more")
        self.assertEqual(self.backend.answerRef, "r1")
        self.assertIn("r1", changes, "a janela precisa saber qual é a última resposta mesmo sem o balão")

    def test_tool_rows_show_the_name_people_know(self):
        self.event("user", text="como está meu dia?")
        self.event("reply", note="modelo")
        self.event("tool", name="ktasks", detail="", ok=True, error="", title="KTasks", icon="view-task", action="Resumir o dia")
        self.event("tool", name="antiga", detail="x", ok=False, error="falhou")
        conversation = self.backend.conversation
        rows = [conversation.index(row) for row in range(conversation.rowCount())]
        tools = [(conversation.data(i, conversation.TEXT), conversation.data(i, conversation.DETAIL), conversation.data(i, conversation.ICON))
                 for i in rows if conversation.data(i, conversation.KIND) == "tool"]
        self.assertEqual(tools, [("KTasks", "Resumir o dia", "view-task"), ("antiga", "x\nfalhou", "")])
        self.assertRegex(conversation.data(rows[0], conversation.TIME), r"^\d\d:\d\d$")

    def test_today_summary_reaches_the_window(self):
        sent = []
        self.backend.engine.send = lambda kind, **data: sent.append(kind)
        self.backend.loadToday()
        self.assertEqual(sent, ["today"])
        self.event("today", routine_done=1, routine_total=3, next="09:00 Estágio", now=False, tasks_today=2, overdue=0)
        self.assertEqual(self.backend.today["routine_total"], 3)

    def test_qml_loads_without_errors(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine

        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("backend", self.backend)
        warnings = []
        engine.warnings.connect(lambda items: warnings.extend(w.toString() for w in items))
        engine.load(QUrl.fromLocalFile(str(DESKTOP_DIR / "qml" / "Main.qml")))
        if any("kirigami" in w.lower() and "not installed" in w.lower() for w in warnings):
            self.skipTest("sem o Kirigami do KDE")
        self.assertTrue(engine.rootObjects(), warnings)
        self.app.processEvents()
        errors = [w for w in warnings if "TypeError" in w or "ReferenceError" in w or "is not a type" in w]
        self.assertEqual(errors, [])
        for window in engine.rootObjects():
            window.deleteLater()
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
