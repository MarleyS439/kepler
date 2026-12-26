"""
Janela do KDE: fila de mensagens, rodapé das respostas e carregamento do QML.

A janela usa o Python e o Qt do sistema. Sem o PySide6 estes testes são pulados; no CI ele vem do pip. O QML
só é carregado quando o Kirigami do KDE está instalado.
"""

import os
import sys
import tempfile
import unittest
import unittest.mock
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
        tools = [i for i in rows if conversation.data(i, conversation.KIND) == "tool"]
        # Ferramentas seguidas viram um grupo só, que abre para mostrar cada uma
        self.assertEqual(len(tools), 1)
        self.assertEqual(conversation.data(tools[0], conversation.TEXT), "2 ferramentas, 1 com erro")
        self.assertEqual(conversation.data(tools[0], conversation.STYLE), "error")
        items = [(item["title"], item["detail"], item["icon"]) for item in conversation.data(tools[0], conversation.ITEMS)]
        self.assertEqual(items, [("KTasks", "Resumir o dia", "view-task"), ("antiga", "x\nfalhou", "")])
        self.assertRegex(conversation.data(rows[0], conversation.TIME), r"^\d\d:\d\d$")

    def test_streaming_reply_matches_the_whole_text(self):
        from markdown import safe_markdown, split_segments

        text = "Veja:\n\n```python\nx = 1\n```\nDepois ````\n```sh\nls\n```\nfim"
        conversation = self.backend.conversation
        self.event("user", text="mostra")
        self.event("reply", note="")
        start = conversation.rowCount()
        # Fragmentos de tamanhos variados, com a tela atualizada a cada um, como na janela
        for begin in range(0, len(text), 3):
            self.event("text", delta=text[begin:begin + 3])
            conversation.flush()
        shown = [(conversation.data(conversation.index(row), conversation.KIND), conversation.data(conversation.index(row), conversation.TEXT))
                 for row in range(start, conversation.rowCount())]
        expected = [(s.kind, safe_markdown(s.text) if s.kind == "text" else s.text) for s in split_segments(text)]
        self.assertEqual(shown, expected)

    def test_conversation_rows(self):
        conversation = self.backend.conversation
        # Uma conversa guardada de outro dia ganha a linha com a data; a resposta depois de uma ferramenta não repete
        # o cabeçalho
        self.event("user", text="pergunta antiga", at="2026-01-02T10:00:00")
        self.event("reply", note="", at="2026-01-02T10:00:00")
        self.event("text", delta="Vou ver.")
        self.event("tool", name="clima", detail="", ok=True, error="")
        self.event("reply", note="")
        self.event("text", delta="Pronto.")
        self.event("footer", text="1s", ref="r1")
        self.event("notice", text="O Claude falhou.", style="warn", action="/brain claude", action_label="Voltar ao Claude agora")
        kinds = [conversation.data(conversation.index(row), conversation.KIND) for row in range(conversation.rowCount())]
        self.assertEqual(kinds, ["day", "user", "header", "text", "tool", "text", "footer", "notice"])
        self.assertEqual(conversation.data(conversation.index(0), conversation.TEXT), "2026-01-02")
        notice = conversation.index(conversation.rowCount() - 1)
        self.assertEqual(conversation.data(notice, conversation.REF), "/brain claude")
        self.assertEqual(conversation.data(notice, conversation.DETAIL), "Voltar ao Claude agora")
        self.assertEqual(conversation.replies, 1)
        self.assertEqual(conversation.find("PERGUNTA antiga"), [1])
        self.assertEqual(conversation.find("pronto"), [5])

    def test_today_summary_reaches_the_window(self):
        sent = []
        self.backend.engine.send = lambda kind, **data: sent.append(kind)
        self.backend.loadToday()
        self.assertEqual(sent, ["today"])
        self.event("today", routine_done=1, routine_total=3, next="09:00 Estágio", now=False, tasks_today=2, overdue=0)
        self.assertEqual(self.backend.today["routine_total"], 3)

    def test_memory_level_needs_steady_readings(self):
        """Perto do limite, a memória sobe e desce a cada leitura: o nível (e o aviso) não pode ir junto."""
        monitor = self.module.ResourceMonitor()
        monitor._timer.stop()
        monitor._level, monitor._pending, monitor._streak = "ok", "ok", 0

        def sample(avail, swap=0):
            total = 12 * 1024 * 1024
            free = int(total * avail / 100)
            info = {"MemTotal": total, "MemAvailable": free, "SwapTotal": 1000, "SwapFree": 1000 - swap * 10}
            with unittest.mock.patch.object(monitor, "_read_meminfo", return_value=info):
                monitor._sample()
            return monitor.level

        # Oscilando em volta dos 15% livres: continua "ok"
        self.assertEqual({sample(a) for a in (14, 16, 14, 16, 14, 16, 14)}, {"ok"})
        # Aperto que se mantém: muda depois de algumas leituras
        levels = [sample(5) for _ in range(monitor.STEADY_SAMPLES)]
        self.assertEqual(levels[-1], "high")
        self.assertNotIn("high", levels[:-1])
        # Logo acima do limite não basta para sair do aperto (folga)
        self.assertEqual({sample(8) for _ in range(6)}, {"high"})
        self.assertEqual([sample(30) for _ in range(monitor.STEADY_SAMPLES)][-1], "ok")

    def test_short_messages_go_to_the_footer_and_fade(self):
        self.backend.copy("texto")
        self.assertEqual(self.backend.status, "")
        self.backend._say("Não encontrei arquivo.txt.")
        self.assertEqual(self.backend.status, "Não encontrei arquivo.txt.")
        self.assertTrue(self.backend._status_timer.isActive())
        self.backend._status_timer.timeout.emit()
        self.assertEqual(self.backend.status, "")

    def test_qml_loads_without_errors(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine

        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("backend", self.backend)
        resources = self.module.ResourceMonitor()
        resources._level = "high"
        engine.rootContext().setContextProperty("machine", resources)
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

    def test_preview_html_combines_sibling_css_and_js_from_same_reply(self):
        self.event("user", text="exemplo anterior")
        self.event("reply", note="modelo")
        self.event("text", delta="```css\n.antigo { color: red; }\n```")
        self.event("footer", text="1s", ref="r0")

        self.event("user", text="crie um botão em html, css e js")
        self.event("reply", note="modelo")
        self.event("text", delta="```html\n<button id=\"b\">Oi</button>\n```\n\n```css\nbutton { color: blue; }\n```\n\n```js\nconsole.log('ok');\n```")
        self.event("footer", text="1s", ref="r1")

        rows = self.backend.conversation._rows
        html_index = next(i for i, row in enumerate(rows) if row["kind"] == "code" and row["detail"] == "html")
        combined = self.backend.previewHtml(html_index)
        self.assertIn('<button id="b">Oi</button>', combined)
        self.assertIn("button { color: blue; }", combined)
        self.assertIn("console.log('ok');", combined)
        self.assertNotIn(".antigo", combined)

        self.backend.openSidePreview(html_index)
        self.assertTrue(self.backend.sidePreview["open"])
        self.assertIn('<button id="b">Oi</button>', self.backend.sidePreview["html"])
        self.backend.closeSidePreview()
        self.assertFalse(self.backend.sidePreview["open"])

    def test_code_sandbox_runs_python_and_blocks_unsupported(self):
        self.assertTrue(self.backend.canRunSandbox("python"))
        self.assertTrue(self.backend.canRunSandbox("java"))
        self.assertFalse(self.backend.canRunSandbox("html"))

        ok_res = self.backend.runCodeSandbox("print(2 + 3)", "python")
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["output"], "5")

        err_res = self.backend.runCodeSandbox("raise ValueError('falha')", "python")
        self.assertFalse(err_res["ok"])
        self.assertIn("ValueError", err_res["output"])


if __name__ == "__main__":
    unittest.main()
