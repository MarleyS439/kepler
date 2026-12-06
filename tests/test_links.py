"""Caminhos e endereços clicáveis nas respostas, na janela e no terminal; e o que o terminal mostra igual à janela."""

import io
import os
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "desktop"))

from links import find_links, link_for  # noqa: E402
from markdown import safe_markdown  # noqa: E402

HOME = os.path.expanduser("~")


class FindLinksTest(unittest.TestCase):
    def found(self, text):
        return [(link.text, link.url) for link in find_links(text)]

    def test_paths_and_urls(self):
        self.assertEqual(self.found("Salvei em ~/Downloads/doc.pdf."), [("~/Downloads/doc.pdf", f"file://{HOME}/Downloads/doc.pdf")])
        self.assertEqual(self.found("veja https://site.com/a?b=1, ok"), [("https://site.com/a?b=1", "https://site.com/a?b=1")])
        self.assertEqual(self.found("pasta /home/u/Projetos/"), [("/home/u/Projetos/", "file:///home/u/Projetos/")])

    def test_ordinary_slashes_are_not_links(self):
        self.assertEqual(self.found("2/3 do total, e/ou a/b, http não, ~ sozinho, ~/"), [])
        self.assertEqual(self.found("a URL foo.com/home/x"), [])

    def test_whole_text_with_spaces(self):
        self.assertEqual(link_for("~/Meus Docs/a b.pdf"), f"file://{HOME}/Meus%20Docs/a%20b.pdf")
        self.assertIsNone(link_for("não é caminho"))


class WindowTest(unittest.TestCase):
    def test_paths_become_markdown_links(self):
        self.assertEqual(safe_markdown("Salvei em ~/Downloads/doc.pdf."),
                         f"Salvei em [~/Downloads/doc.pdf](file://{HOME}/Downloads/doc.pdf).")
        self.assertIn(f"[`~/Meus Docs/a b.pdf`](file://{HOME}/Meus%20Docs/a%20b.pdf)", safe_markdown("em `~/Meus Docs/a b.pdf`"))
        self.assertIn(r"[/home/u/my\_file.txt]", safe_markdown("abra /home/u/my_file.txt"))

    def test_existing_links_and_code_are_kept(self):
        self.assertEqual(safe_markdown("[site](https://x.com/y)"), "[site](https://x.com/y)")
        self.assertEqual(safe_markdown("use `a < b`"), "use `a < b`")
        # Imagem remota continua sem carregar
        self.assertFalse(safe_markdown("![x](https://site.com/r.png)").startswith("!"))

    def test_html_in_a_link_is_escaped(self):
        self.assertNotIn("<", safe_markdown("https://site.com/a<script>"))


class TerminalTest(unittest.TestCase):
    def render(self, text):
        from rich.console import ColorSystem

        from ui import render
        from ui.theme import console

        buffer = io.StringIO()
        with patch.object(console, "_file", buffer), patch.object(console, "_force_terminal", True), \
                patch.object(console, "_color_system", ColorSystem.TRUECOLOR), patch.object(render.events, "active", return_value=False):
            renderer = render.StreamRenderer()
            renderer.feed(text)
            renderer.close()
        return buffer.getvalue()

    def test_osc8_hyperlinks(self):
        output = self.render("Salvei em ~/Downloads/doc.pdf. Veja `https://site.com` e 2/3.\n")
        links = re.findall(r"\x1b\]8;[^;]*;([^\x1b]+)\x1b\\", output)
        self.assertEqual(links, [f"file://{HOME}/Downloads/doc.pdf", "https://site.com"])
        self.assertIn("2/3.", re.sub(r"\x1b\[[0-9;]*m", "", output))

    def test_tool_line_uses_the_known_name(self):
        from ui import render
        from ui.theme import console

        with console.capture() as capture, patch.object(render.events, "active", return_value=False):
            render.tool_line("memoria", {"lembranças": "1 anotação"}, "ok", 0.0)
        self.assertIn("Memória", capture.get())
        self.assertNotIn("0.0s", capture.get())

    def test_notice_action_is_shown_as_a_command(self):
        from ui import render
        from ui.theme import console

        with console.capture() as capture, patch.object(render.events, "emit", return_value=False):
            render.notice("O Gemini voltou.", action="/cerebro gemini", action_label="Voltar ao Gemini agora")
        self.assertIn("Voltar ao Gemini agora: /cerebro gemini", capture.get())

    def test_rating_reasons(self):
        from core import feedback
        from ui import commands

        with patch.object(feedback, "last_id", return_value="r1"), patch.object(feedback, "rate", return_value=True) as rate, \
                patch.object(commands, "notice"):
            commands.handle_command("/ruim ouviu,demorou pedi o clima de Recife")
        rate.assert_called_once_with("r1", feedback.BAD, ["ouviu", "demorou"], "pedi o clima de Recife")


class OpenLinkTest(unittest.TestCase):
    def test_programs_are_never_run_from_a_link(self):
        import tempfile

        try:
            import app
        except (ImportError, SystemExit):
            self.skipTest("sem o PySide6")
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder, "x.txt")
            script.write_text("echo oi")
            self.assertFalse(app._runnable(script))
            os.chmod(script, 0o755)
            self.assertTrue(app._runnable(script))
            self.assertTrue(app._runnable(Path(folder, "atalho.desktop")))
            self.assertFalse(app._runnable(Path(folder, "doc.pdf")))



class CardTest(unittest.TestCase):
    """A janela mostra o cartão do dia no lugar do texto igual; um texto diferente vem abaixo dele."""

    def setUp(self):
        try:
            import app
        except (ImportError, SystemExit):
            self.skipTest("sem o PySide6")
        self.backend = app.Backend.__new__(app.Backend)
        self.shown, self.fed = [], []
        conversation = type("C", (), {"add_card": lambda _, kind, data: self.shown.append(kind),
                                      "feed": lambda _, text: self.fed.append(text)})()
        self.backend._conversation = conversation

    def start(self, text):
        self.backend._card = {"kind": "agenda", "data": {"text": text}, "seen": ""}

    def test_same_text_is_replaced_by_the_card(self):
        self.start("Hoje no KTasks: 1 bloco.\n\nRotina")
        self.assertEqual(self.backend._card_text("Hoje no KTasks: "), "")
        self.assertEqual(self.backend._card_text("1 bloco.\n\nRotina"), "")
        self.assertEqual(self.shown, ["agenda"])
        self.assertEqual(self.fed, [])

    def test_other_text_comes_after_the_card(self):
        self.start("Hoje no KTasks: 1 bloco.")
        self.assertEqual(self.backend._card_text("Seu dia está tranquilo"), "Seu dia está tranquilo")
        self.assertEqual(self.shown, ["agenda"])

    def test_text_after_the_card_text_is_kept(self):
        self.start("Resumo.")
        self.assertEqual(self.backend._card_text("Resumo. Quer que eu abra o KTasks?"), " Quer que eu abra o KTasks?")


if __name__ == "__main__":
    unittest.main()
